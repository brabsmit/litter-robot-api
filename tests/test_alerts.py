import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.alerts import (
    evaluate_robot, evaluate_pet, AlertResult, PetAlertResult,
    PET_WARNING_HOURS, PET_URGENT_HOURS,
    FREQUENCY_SPIKE_WARNING_MULTIPLIER, FREQUENCY_SPIKE_URGENT_MULTIPLIER,
    is_weight_suspiciously_stable,
    PetStats, evaluate_pet_with_stats,
)


def _make_robot(
    name="Living Room",
    status_text="Ready",
    is_waste_drawer_full=False,
    is_online=True,
    last_seen=None,
):
    """Create a mock robot with the given properties."""
    robot = MagicMock()
    robot.name = name
    robot.status_text = status_text
    robot.is_waste_drawer_full = is_waste_drawer_full
    robot.is_online = is_online
    robot.last_seen = last_seen or datetime.now(timezone.utc)
    return robot


def _make_activity(timestamp, action):
    """Create a mock activity entry."""
    a = MagicMock()
    a.timestamp = timestamp
    a.action = action
    return a


class TestEvaluateRobot:
    def test_healthy_robot_no_alert(self):
        robot = _make_robot()
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=2), "Clean Cycle Complete"),
            _make_activity(now - timedelta(hours=6), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is None

    def test_offline_robot_alerts(self):
        robot = _make_robot(is_online=False, status_text="Offline")
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "offline" in result.reason.lower()

    def test_drawer_full_alerts(self):
        robot = _make_robot(
            is_waste_drawer_full=True, status_text="Drawer Full"
        )
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "drawer" in result.reason.lower()

    def test_no_cycles_in_24h_alerts(self):
        robot = _make_robot()
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=30), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "no cleaning cycles" in result.reason.lower()

    def test_empty_activity_alerts(self):
        robot = _make_robot()
        result = evaluate_robot(robot, [])
        assert result is not None
        assert "no cleaning cycles" in result.reason.lower()

    def test_error_status_alerts(self):
        robot = _make_robot(status_text="Cat Sensor Fault")
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "cat sensor fault" in result.reason.lower()

    def test_bonnet_removed_alerts(self):
        robot = _make_robot(status_text="Bonnet Removed")
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "bonnet removed" in result.reason.lower()

    def test_multiple_problems_includes_all(self):
        robot = _make_robot(
            is_online=False,
            is_waste_drawer_full=True,
            status_text="Offline",
        )
        result = evaluate_robot(robot, [])
        assert result is not None
        assert "offline" in result.reason.lower()
        assert "drawer" in result.reason.lower()

    def test_non_cycle_activity_does_not_suppress_alert(self):
        robot = _make_robot()
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Litter Level: Low"),
            _make_activity(now - timedelta(hours=30), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "no cleaning cycles" in result.reason.lower()

    def test_alert_result_contains_robot_name(self):
        robot = _make_robot(name="Upstairs", is_online=False, status_text="Offline")
        activities = [
            _make_activity(
                datetime.now(timezone.utc) - timedelta(hours=1),
                "Clean Cycle Complete",
            ),
        ]
        result = evaluate_robot(robot, activities)
        assert result.robot_name == "Upstairs"

    def test_alert_result_contains_last_cycle(self):
        robot = _make_robot(is_online=False, status_text="Offline")
        now = datetime.now(timezone.utc)
        cycle_time = now - timedelta(hours=5)
        activities = [_make_activity(cycle_time, "Clean Cycle Complete")]
        result = evaluate_robot(robot, activities)
        assert result.last_cycle_time == cycle_time


class TestPetAlertResult:
    def test_pet_alert_result_fields(self):
        alert = PetAlertResult(
            pet_name="Biggie",
            tier="WARNING",
            reason="No visits in 16 hours",
            hours_since_last_visit=16.5,
            visits_24h=0,
            avg_daily_visits_7d=2.5,
        )
        assert alert.pet_name == "Biggie"
        assert alert.tier == "WARNING"
        assert alert.reason == "No visits in 16 hours"
        assert alert.hours_since_last_visit == 16.5
        assert alert.visits_24h == 0
        assert alert.avg_daily_visits_7d == 2.5

    def test_constants_exist(self):
        assert PET_WARNING_HOURS == 16
        assert PET_URGENT_HOURS == 20


def _make_weight_measurement(timestamp, weight):
    """Create a mock WeightMeasurement."""
    m = MagicMock()
    m.timestamp = timestamp
    m.weight = weight
    return m


def _make_pet(name="Biggie", is_active=True, weight_history=None):
    """Create a mock Pet with fetch_weight_history."""
    pet = MagicMock()
    pet.name = name
    pet.is_active = is_active
    pet.fetch_weight_history = AsyncMock(return_value=weight_history or [])
    pet.weight_history = weight_history or []
    return pet


class TestEvaluatePet:
    def test_healthy_pet_no_alert(self):
        now = datetime.now(timezone.utc)
        history = [
            _make_weight_measurement(now - timedelta(hours=2), 13.3),
            _make_weight_measurement(now - timedelta(hours=8), 13.3),
            _make_weight_measurement(now - timedelta(hours=14), 13.3),
        ]
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert result == []

    def test_no_visits_16h_warning(self):
        now = datetime.now(timezone.utc)
        history = [
            _make_weight_measurement(now - timedelta(hours=17), 13.3),
        ]
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert len(result) == 1
        assert result[0].tier == "WARNING"
        assert result[0].pet_name == "Biggie"
        assert "16" in result[0].reason

    def test_no_visits_20h_urgent(self):
        now = datetime.now(timezone.utc)
        history = [
            _make_weight_measurement(now - timedelta(hours=21), 13.3),
        ]
        pet = _make_pet(name="Smalls", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert len(result) == 1
        assert result[0].tier == "URGENT"
        assert result[0].pet_name == "Smalls"

    def test_frequency_drop_warning(self):
        now = datetime.now(timezone.utc)
        # 7-day history: 3 visits/day for days 2-7, but only 1 in last 24h
        history = []
        # 1 visit in last 24h (recent enough to not trigger zero-visit)
        history.append(_make_weight_measurement(now - timedelta(hours=10), 13.7))
        # 3 visits/day for the previous 6 days
        for day in range(1, 7):
            for hour_offset in [6, 12, 18]:
                history.append(
                    _make_weight_measurement(
                        now - timedelta(days=day, hours=hour_offset), 13.7
                    )
                )
        pet = _make_pet(name="Smalls", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert any(a.tier == "WARNING" and "frequency" in a.reason.lower() for a in result)

    def test_inactive_pet_skipped(self):
        pet = _make_pet(name="Biggie", is_active=False)
        result = asyncio.run(evaluate_pet(pet))
        assert result == []

    def test_empty_history_warning_only(self):
        pet = _make_pet(name="Biggie", weight_history=[])
        result = asyncio.run(evaluate_pet(pet))
        assert len(result) == 1
        assert result[0].tier == "WARNING"
        assert "no visit data" in result[0].reason.lower()

    def test_sparse_data_skips_frequency_check(self):
        now = datetime.now(timezone.utc)
        # Only 3 days of data, 1 visit per day -- avg is 1.0 which is < MIN_AVG
        history = [
            _make_weight_measurement(now - timedelta(hours=2), 13.3),
            _make_weight_measurement(now - timedelta(days=1, hours=2), 13.3),
            _make_weight_measurement(now - timedelta(days=2, hours=2), 13.3),
        ]
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        # Should not trigger frequency alert (avg 1.0 < 1.5 threshold)
        assert not any("frequency" in a.reason.lower() for a in result)

    def test_frequency_spike_warning(self):
        now = datetime.now(timezone.utc)
        # 7-day history: 2 visits/day baseline for days 2-7
        history = []
        for day in range(1, 7):
            for hour_offset in [8, 20]:
                history.append(
                    _make_weight_measurement(
                        now - timedelta(days=day, hours=hour_offset), 13.3
                    )
                )
        # 5 visits in last 24h (2.5x the 2/day baseline = above 2x threshold)
        # Use varied weights so corroboration does NOT upgrade to URGENT
        weights = [13.30, 13.22, 13.35, 13.18, 13.28]
        for i, hour in enumerate(range(1, 6)):
            history.append(
                _make_weight_measurement(
                    now - timedelta(hours=hour), weights[i]
                )
            )
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert any(
            a.tier == "WARNING" and "spike" in a.reason.lower() for a in result
        )

    def test_frequency_spike_urgent(self):
        now = datetime.now(timezone.utc)
        # 7-day history: 2 visits/day baseline for days 2-7
        history = []
        for day in range(1, 7):
            for hour_offset in [8, 20]:
                history.append(
                    _make_weight_measurement(
                        now - timedelta(days=day, hours=hour_offset), 13.3
                    )
                )
        # 10 visits in last 24h
        # avg_daily_7d = (10 + 12) / 7 = ~3.14
        # 10 > 3.14 * 3.0 = 9.43 => True (above 3x URGENT threshold)
        for hour in range(1, 11):
            history.append(
                _make_weight_measurement(now - timedelta(hours=hour), 13.3)
            )
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert any(
            a.tier == "URGENT" and "spike" in a.reason.lower() for a in result
        )

    def test_frequency_spike_upgraded_by_stable_weight(self):
        """A WARNING spike should upgrade to URGENT if weight is stable."""
        now = datetime.now(timezone.utc)
        # 7-day baseline: 2 visits/day
        history = []
        for day in range(1, 7):
            for hour_offset in [8, 20]:
                history.append(
                    _make_weight_measurement(
                        now - timedelta(days=day, hours=hour_offset), 13.3
                    )
                )
        # 5 visits in last 24h (2.5x = WARNING level) with IDENTICAL weights
        for hour in range(1, 6):
            history.append(
                _make_weight_measurement(now - timedelta(hours=hour), 13.3)
            )
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        spike_alerts = [a for a in result if "spike" in a.reason.lower()]
        assert len(spike_alerts) == 1
        assert spike_alerts[0].tier == "URGENT"
        assert "stable weight" in spike_alerts[0].reason.lower()

    def test_frequency_spike_not_upgraded_with_varied_weight(self):
        """A WARNING spike should stay WARNING if weight varies normally."""
        now = datetime.now(timezone.utc)
        # 7-day baseline: 2 visits/day
        history = []
        for day in range(1, 7):
            for hour_offset in [8, 20]:
                history.append(
                    _make_weight_measurement(
                        now - timedelta(days=day, hours=hour_offset), 13.3
                    )
                )
        # 5 visits in last 24h (2.5x = WARNING level) with VARIED weights
        weights = [13.30, 13.22, 13.35, 13.18, 13.28]
        for i, hour in enumerate(range(1, 6)):
            history.append(
                _make_weight_measurement(
                    now - timedelta(hours=hour), weights[i]
                )
            )
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        spike_alerts = [a for a in result if "spike" in a.reason.lower()]
        assert len(spike_alerts) == 1
        assert spike_alerts[0].tier == "WARNING"

    def test_no_spike_at_normal_frequency(self):
        now = datetime.now(timezone.utc)
        # 7-day history: 3 visits/day, and 3 visits in last 24h (1x = no spike)
        history = []
        for day in range(0, 7):
            for hour_offset in [6, 12, 18]:
                history.append(
                    _make_weight_measurement(
                        now - timedelta(days=day, hours=hour_offset), 13.3
                    )
                )
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert not any("spike" in a.reason.lower() for a in result)


class TestWeightStability:
    def test_varied_weights_not_stable(self):
        """Normal elimination pattern: weight varies across visits."""
        now = datetime.now(timezone.utc)
        measurements = [
            _make_weight_measurement(now - timedelta(hours=1), 13.30),
            _make_weight_measurement(now - timedelta(hours=2), 13.22),
            _make_weight_measurement(now - timedelta(hours=3), 13.35),
            _make_weight_measurement(now - timedelta(hours=4), 13.18),
            _make_weight_measurement(now - timedelta(hours=5), 13.28),
        ]
        assert is_weight_suspiciously_stable(measurements) is False

    def test_identical_weights_is_stable(self):
        """Straining pattern: weight identical across many visits."""
        now = datetime.now(timezone.utc)
        measurements = [
            _make_weight_measurement(now - timedelta(hours=1), 13.30),
            _make_weight_measurement(now - timedelta(hours=2), 13.30),
            _make_weight_measurement(now - timedelta(hours=3), 13.30),
            _make_weight_measurement(now - timedelta(hours=4), 13.30),
            _make_weight_measurement(now - timedelta(hours=5), 13.30),
        ]
        assert is_weight_suspiciously_stable(measurements) is True

    def test_near_identical_weights_is_stable(self):
        """Straining with minor scale noise."""
        now = datetime.now(timezone.utc)
        measurements = [
            _make_weight_measurement(now - timedelta(hours=1), 13.30),
            _make_weight_measurement(now - timedelta(hours=2), 13.31),
            _make_weight_measurement(now - timedelta(hours=3), 13.29),
            _make_weight_measurement(now - timedelta(hours=4), 13.30),
            _make_weight_measurement(now - timedelta(hours=5), 13.31),
        ]
        assert is_weight_suspiciously_stable(measurements) is True

    def test_too_few_measurements_returns_false(self):
        """Can't determine stability with fewer than 3 measurements."""
        now = datetime.now(timezone.utc)
        measurements = [
            _make_weight_measurement(now - timedelta(hours=1), 13.30),
            _make_weight_measurement(now - timedelta(hours=2), 13.30),
        ]
        assert is_weight_suspiciously_stable(measurements) is False

    def test_empty_measurements_returns_false(self):
        assert is_weight_suspiciously_stable([]) is False


class TestEvaluatePetWithStats:
    def test_healthy_pet_returns_stats_and_no_alerts(self):
        now = datetime.now(timezone.utc)
        history = [
            _make_weight_measurement(now - timedelta(hours=2), 13.6),
            _make_weight_measurement(now - timedelta(hours=8), 13.5),
            _make_weight_measurement(now - timedelta(hours=14), 13.7),
        ]
        pet = _make_pet(name="Smalls", weight_history=history)
        stats, alerts = asyncio.run(evaluate_pet_with_stats(pet))
        assert alerts == []
        assert stats.pet_name == "Smalls"
        assert stats.weight_lbs == 13.6  # most recent measurement
        assert stats.visits_24h == 3
        assert stats.hours_since_last_visit == 2.0

    def test_inactive_pet_returns_none_stats(self):
        pet = _make_pet(name="Biggie", is_active=False)
        stats, alerts = asyncio.run(evaluate_pet_with_stats(pet))
        assert stats is None
        assert alerts == []

    def test_empty_history_returns_zeroed_stats_with_warning(self):
        pet = _make_pet(name="Biggie", weight_history=[])
        stats, alerts = asyncio.run(evaluate_pet_with_stats(pet))
        assert stats.pet_name == "Biggie"
        assert stats.weight_lbs is None
        assert stats.visits_24h == 0
        assert stats.avg_daily_visits_7d == 0
        assert stats.hours_since_last_visit is None
        assert len(alerts) == 1
        assert "no visit data" in alerts[0].reason.lower()

    def test_alerting_pet_returns_both_stats_and_alerts(self):
        now = datetime.now(timezone.utc)
        history = [_make_weight_measurement(now - timedelta(hours=21), 13.3)]
        pet = _make_pet(name="Smalls", weight_history=history)
        stats, alerts = asyncio.run(evaluate_pet_with_stats(pet))
        assert stats.visits_24h == 1
        assert len(alerts) == 1
        assert alerts[0].tier == "URGENT"

    def test_evaluate_pet_still_returns_alerts_only(self):
        # Existing public API is a thin delegate; behavior identical
        now = datetime.now(timezone.utc)
        history = [_make_weight_measurement(now - timedelta(hours=21), 13.3)]
        pet = _make_pet(name="Smalls", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        assert len(result) == 1
        assert result[0].tier == "URGENT"
