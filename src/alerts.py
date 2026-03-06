from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


ERROR_STATUSES = {
    "cat sensor fault",
    "cat sensor timing",
    "cat sensor interrupted",
    "bonnet removed",
    "pinch detect",
    "motor fault",
    "torque fault",
}

INACTIVITY_THRESHOLD = timedelta(hours=24)


@dataclass
class AlertResult:
    robot_name: str
    reason: str
    status: str
    last_cycle_time: datetime | None


def evaluate_robot(robot, activities: list) -> AlertResult | None:
    """Evaluate a robot's state and return an AlertResult if something is wrong."""
    problems: list[str] = []

    if not robot.is_online:
        problems.append("Robot is offline")

    if robot.is_waste_drawer_full:
        problems.append("Waste drawer is full")

    status_lower = robot.status_text.lower()
    for error in ERROR_STATUSES:
        if error in status_lower:
            problems.append(f"Error status: {robot.status_text}")
            break

    last_cycle_time = _get_last_cycle_time(activities)

    now = datetime.now(timezone.utc)
    if last_cycle_time is None:
        problems.append("No cleaning cycles found in activity history")
    elif now - last_cycle_time > INACTIVITY_THRESHOLD:
        hours_ago = int((now - last_cycle_time).total_seconds() / 3600)
        problems.append(f"No cleaning cycles in the last {hours_ago} hours")

    if not problems:
        return None

    return AlertResult(
        robot_name=robot.name,
        reason="; ".join(problems),
        status=robot.status_text,
        last_cycle_time=last_cycle_time,
    )


def _get_last_cycle_time(activities: list) -> datetime | None:
    """Find the most recent clean cycle timestamp."""
    cycle_times = [
        a.timestamp
        for a in activities
        if "clean" in a.action.lower() and "complete" in a.action.lower()
    ]
    if not cycle_times:
        return None
    return max(cycle_times)
