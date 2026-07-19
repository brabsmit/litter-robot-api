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

PET_WARNING_HOURS = 16
PET_URGENT_HOURS = 20
FREQUENCY_DROP_THRESHOLD = 0.5
MIN_AVG_FOR_FREQUENCY_CHECK = 1.5
FREQUENCY_SPIKE_WARNING_MULTIPLIER = 2.0
FREQUENCY_SPIKE_URGENT_MULTIPLIER = 3.0


@dataclass
class PetAlertResult:
    pet_name: str
    tier: str  # "WARNING" or "URGENT"
    reason: str
    hours_since_last_visit: float
    visits_24h: int
    avg_daily_visits_7d: float


@dataclass
class PetStats:
    """Usage stats for a pet, computed for every active cat (alerting or not)."""

    pet_name: str
    weight_lbs: float | None
    visits_24h: int
    avg_daily_visits_7d: float
    hours_since_last_visit: float | None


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

    status_lower = str(robot.status_text).lower()
    for error in ERROR_STATUSES:
        if error in status_lower:
            problems.append(f"Error status: {status_lower}")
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
        status=str(robot.status_text),
        last_cycle_time=last_cycle_time,
    )


def _get_last_cycle_time(activities: list) -> datetime | None:
    """Find the most recent clean cycle timestamp."""
    cycle_times = [
        a.timestamp
        for a in activities
        if "clean" in str(a.action).lower() and "complete" in str(a.action).lower()
    ]
    if not cycle_times:
        return None
    return max(cycle_times)


WEIGHT_STABILITY_THRESHOLD = 0.03  # lbs — below this stdev, weight is suspiciously stable
MIN_MEASUREMENTS_FOR_STABILITY = 3


def is_weight_suspiciously_stable(measurements: list) -> bool:
    """Check if weight readings are suspiciously stable across visits.

    A cat that urinates loses ~0.04-0.11 lbs per void. If weight barely
    changes across many visits, the cat may not be eliminating.
    """
    if len(measurements) < MIN_MEASUREMENTS_FOR_STABILITY:
        return False

    weights = [m.weight for m in measurements]
    mean = sum(weights) / len(weights)
    variance = sum((w - mean) ** 2 for w in weights) / len(weights)
    stdev = variance ** 0.5

    return stdev < WEIGHT_STABILITY_THRESHOLD


async def evaluate_pet_with_stats(pet) -> tuple[PetStats | None, list[PetAlertResult]]:
    """Evaluate a pet's litter box usage.

    Returns (stats, alerts). Stats are computed for every active pet so
    healthy cats still produce dashboard data; inactive pets return (None, []).
    """
    if not pet.is_active:
        return None, []

    await pet.fetch_weight_history(limit=50)
    history = pet.weight_history

    if not history:
        stats = PetStats(
            pet_name=pet.name,
            weight_lbs=None,
            visits_24h=0,
            avg_daily_visits_7d=0,
            hours_since_last_visit=None,
        )
        return stats, [
            PetAlertResult(
                pet_name=pet.name,
                tier="WARNING",
                reason="No visit data available",
                hours_since_last_visit=-1,
                visits_24h=0,
                avg_daily_visits_7d=0,
            )
        ]

    now = datetime.now(timezone.utc)
    alerts: list[PetAlertResult] = []

    # Calculate metrics
    most_recent = max(history, key=lambda m: m.timestamp)
    hours_since = (now - most_recent.timestamp).total_seconds() / 3600

    visits_24h = sum(1 for m in history if (now - m.timestamp).total_seconds() < 86400)

    visits_7d = sum(
        1 for m in history if (now - m.timestamp).total_seconds() < 7 * 86400
    )
    avg_daily_7d = visits_7d / 7

    stats = PetStats(
        pet_name=pet.name,
        weight_lbs=most_recent.weight,
        visits_24h=visits_24h,
        avg_daily_visits_7d=round(avg_daily_7d, 1),
        hours_since_last_visit=round(hours_since, 1),
    )

    # Zero-visit alerts (urgent supersedes warning)
    if hours_since >= PET_URGENT_HOURS:
        alerts.append(
            PetAlertResult(
                pet_name=pet.name,
                tier="URGENT",
                reason=f"No visits in {int(hours_since)} hours (urgent: >{PET_URGENT_HOURS}h)",
                hours_since_last_visit=round(hours_since, 1),
                visits_24h=visits_24h,
                avg_daily_visits_7d=round(avg_daily_7d, 1),
            )
        )
    elif hours_since >= PET_WARNING_HOURS:
        alerts.append(
            PetAlertResult(
                pet_name=pet.name,
                tier="WARNING",
                reason=f"No visits in {int(hours_since)} hours (warning: >{PET_WARNING_HOURS}h)",
                hours_since_last_visit=round(hours_since, 1),
                visits_24h=visits_24h,
                avg_daily_visits_7d=round(avg_daily_7d, 1),
            )
        )

    # Frequency drop alert
    if avg_daily_7d >= MIN_AVG_FOR_FREQUENCY_CHECK:
        if visits_24h < avg_daily_7d * FREQUENCY_DROP_THRESHOLD:
            alerts.append(
                PetAlertResult(
                    pet_name=pet.name,
                    tier="WARNING",
                    reason=(
                        f"Frequency drop: {visits_24h} visits in 24h "
                        f"vs {round(avg_daily_7d, 1)} avg/day"
                    ),
                    hours_since_last_visit=round(hours_since, 1),
                    visits_24h=visits_24h,
                    avg_daily_visits_7d=round(avg_daily_7d, 1),
                )
            )

    # Frequency spike alert (possible straining/blockage)
    if avg_daily_7d >= MIN_AVG_FOR_FREQUENCY_CHECK:
        recent_measurements = [
            m for m in history if (now - m.timestamp).total_seconds() < 86400
        ]
        if visits_24h > avg_daily_7d * FREQUENCY_SPIKE_URGENT_MULTIPLIER:
            alerts.append(
                PetAlertResult(
                    pet_name=pet.name,
                    tier="URGENT",
                    reason=(
                        f"Frequency spike: {visits_24h} visits in 24h "
                        f"vs {round(avg_daily_7d, 1)} avg/day "
                        f"(possible straining/blockage)"
                    ),
                    hours_since_last_visit=round(hours_since, 1),
                    visits_24h=visits_24h,
                    avg_daily_visits_7d=round(avg_daily_7d, 1),
                )
            )
        elif visits_24h > avg_daily_7d * FREQUENCY_SPIKE_WARNING_MULTIPLIER:
            stable = is_weight_suspiciously_stable(recent_measurements)
            tier = "URGENT" if stable else "WARNING"
            reason = (
                f"Frequency spike: {visits_24h} visits in 24h "
                f"vs {round(avg_daily_7d, 1)} avg/day "
                f"(possible straining/blockage)"
            )
            if stable:
                reason += "; corroborated by stable weight across visits"
            alerts.append(
                PetAlertResult(
                    pet_name=pet.name,
                    tier=tier,
                    reason=reason,
                    hours_since_last_visit=round(hours_since, 1),
                    visits_24h=visits_24h,
                    avg_daily_visits_7d=round(avg_daily_7d, 1),
                )
            )

    return stats, alerts


async def evaluate_pet(pet) -> list[PetAlertResult]:
    """Evaluate a pet's litter box usage and return alerts for anomalies."""
    _, alerts = await evaluate_pet_with_stats(pet)
    return alerts
