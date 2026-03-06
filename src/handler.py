import asyncio
import logging

import boto3
from pylitterbot import Account

from src.alerts import evaluate_robot
from src.email import format_alert_email

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

ssm = boto3.client("ssm")
ses = boto3.client("ses")


def _get_param(name: str, decrypt: bool = False) -> str:
    resp = ssm.get_parameter(Name=name, WithDecryption=decrypt)
    return resp["Parameter"]["Value"]


async def _check_robots() -> tuple[list, str | None]:
    """Connect to Whisker API and evaluate all robots. Returns (alerts, error)."""
    username = _get_param("/litter-robot/whisker-username", decrypt=True)
    password = _get_param("/litter-robot/whisker-password", decrypt=True)

    account = Account()
    try:
        await account.connect(username=username, password=password, load_robots=True)

        alerts = []
        for robot in account.robots:
            activities = await robot.get_activity_history(limit=100)
            result = evaluate_robot(robot, activities)
            if result is not None:
                alerts.append(result)

        return alerts, None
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


def handler(event, context):
    """Lambda entry point."""
    # Try up to 2 times
    last_error = None
    for attempt in range(2):
        try:
            alerts, error = asyncio.run(_check_robots())
            last_error = None
            break
        except Exception as e:
            logger.warning("Attempt %d failed: %s", attempt + 1, e)
            last_error = str(e)

    if last_error:
        subject, body = format_alert_email([], api_error=last_error)
        _send_email(subject, body)
        return {"statusCode": 200, "body": f"API error, alert sent: {last_error}"}

    if alerts:
        subject, body = format_alert_email(alerts)
        _send_email(subject, body)
        return {"statusCode": 200, "body": f"Alerts sent for {len(alerts)} robot(s)"}

    logger.info("All robots healthy, no alerts.")
    return {"statusCode": 200, "body": "No alerts, all robots healthy"}
