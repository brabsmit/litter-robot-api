import asyncio
import logging
import urllib.error

import boto3
from pylitterbot import Account

from src.alerts import evaluate_robot, evaluate_pet_with_stats
from src.email import format_alert_email
from src.snapshot import build_snapshot, post_snapshot

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

ssm = boto3.client("ssm")
ses = boto3.client("ses")


def _get_param(name: str, decrypt: bool = False) -> str:
    resp = ssm.get_parameter(Name=name, WithDecryption=decrypt)
    return resp["Parameter"]["Value"]


async def _check_robots_and_pets() -> tuple[list, list, dict]:
    """Connect to Whisker API and evaluate all robots and pets.
    Returns (robot_alerts, pet_alerts, snapshot).
    """
    username = _get_param("/litter-robot/whisker-username", decrypt=True)
    password = _get_param("/litter-robot/whisker-password", decrypt=True)

    account = Account()
    try:
        await account.connect(
            username=username, password=password, load_robots=True, load_pets=True
        )

        robot_alerts = []
        robot_pairs = []
        for robot in account.robots:
            activities = await robot.get_activity_history(limit=100)
            robot_pairs.append((robot, activities))
            result = evaluate_robot(robot, activities)
            if result is not None:
                robot_alerts.append(result)

        pet_alerts = []
        pet_stats = []
        for pet in account.pets:
            stats, results = await evaluate_pet_with_stats(pet)
            if stats is not None:
                pet_stats.append(stats)
            pet_alerts.extend(results)

        try:
            snapshot = build_snapshot(robot_pairs, pet_stats, pet_alerts)
        except Exception as e:
            logger.warning("Snapshot build failed (non-fatal): %s", e)
            snapshot = {"robot": {}, "cats": []}
        return robot_alerts, pet_alerts, snapshot
    finally:
        await account.disconnect()


def _send_email(subject: str, body: str) -> None:
    from_addr = _get_param("/litter-robot/alert-email-from")
    to_addr = _get_param("/litter-robot/alert-email-to")

    ses.send_email(
        Source=from_addr,
        Destination={"ToAddresses": [to_addr]},
        Message={
            "Subject": {"Data": subject},
            "Body": {"Text": {"Data": body}},
        },
    )


def _post_snapshot_safe(snapshot: dict) -> None:
    """Post the dashboard snapshot; failures are logged, never raised.
    Email alerting must not depend on the dashboard being reachable."""
    try:
        url = _get_param("/litter-robot/supabase-url")
        key = _get_param("/litter-robot/supabase-service-key", decrypt=True)
        post_snapshot(url, key, snapshot)
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")[:500]
        except Exception:
            detail = ""
        logger.warning("Snapshot post failed (non-fatal): %s %s", e, detail)
    except Exception as e:
        logger.warning("Snapshot post failed (non-fatal): %s", e)


def handler(event, context):
    """Lambda entry point."""
    last_error = None
    for attempt in range(2):
        try:
            robot_alerts, pet_alerts, snapshot = asyncio.run(_check_robots_and_pets())
            last_error = None
            break
        except Exception as e:
            logger.warning("Attempt %d failed: %s", attempt + 1, e)
            last_error = str(e)

    if last_error:
        subject, body = format_alert_email([], api_error=last_error)
        _send_email(subject, body)
        return {"statusCode": 200, "body": f"API error, alert sent: {last_error}"}

    if robot_alerts or pet_alerts:
        subject, body = format_alert_email(robot_alerts, pet_alerts=pet_alerts)
        _send_email(subject, body)
        result = {"statusCode": 200, "body": f"Alerts sent for {len(robot_alerts)} robot(s), {len(pet_alerts)} pet(s)"}
    else:
        logger.info("All robots and pets healthy, no alerts.")
        result = {"statusCode": 200, "body": "No alerts, all robots and pets healthy"}

    _post_snapshot_safe(snapshot)
    return result
