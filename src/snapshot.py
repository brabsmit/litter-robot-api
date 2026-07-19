import json
import logging
import urllib.request

from src.alerts import PetAlertResult, PetStats, _get_last_cycle_time

logger = logging.getLogger(__name__)

_TIER_RANK = {"WARNING": 1, "URGENT": 2}


def build_snapshot(
    robots: list[tuple],
    pet_stats: list[PetStats],
    pet_alerts: list[PetAlertResult],
) -> dict:
    """Assemble the dashboard snapshot payload.

    `robots` is a list of (robot, activities) pairs; the UI assumes one
    robot, so only the first is included.
    """
    robot_payload: dict = {}
    if robots:
        robot, activities = robots[0]
        last_cycle = _get_last_cycle_time(activities)
        robot_payload = {
            "name": robot.name,
            "online": bool(robot.is_online),
            "drawer_full_pct": getattr(robot, "waste_drawer_level", None),
            "litter_level_pct": getattr(robot, "litter_level", None),
            "cycle_count": getattr(robot, "cycle_count", None),
            "last_clean_cycle": last_cycle.isoformat() if last_cycle else None,
            "status": str(robot.status_text) if robot.status_text is not None else None,
        }

    worst: dict[str, PetAlertResult] = {}
    for alert in pet_alerts:
        current = worst.get(alert.pet_name)
        if current is None or _TIER_RANK[alert.tier] > _TIER_RANK[current.tier]:
            worst[alert.pet_name] = alert

    cats = []
    for stats in pet_stats:
        alert = worst.get(stats.pet_name)
        cats.append(
            {
                "name": stats.pet_name,
                "weight_lbs": stats.weight_lbs,
                "visits_24h": stats.visits_24h,
                "avg_visits_7d": stats.avg_daily_visits_7d,
                "alert_level": alert.tier if alert else "OK",
                "alert_reason": alert.reason if alert else None,
            }
        )

    return {"robot": robot_payload, "cats": cats}


def post_snapshot(supabase_url: str, service_key: str, snapshot: dict) -> bool:
    """POST one snapshot row to Supabase. Raises on failure; caller decides
    whether that is fatal (the Lambda treats it as non-fatal)."""
    req = urllib.request.Request(
        supabase_url.rstrip("/") + "/rest/v1/litter_snapshots",
        data=json.dumps(snapshot).encode("utf-8"),
        headers={
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return 200 <= resp.status < 300
