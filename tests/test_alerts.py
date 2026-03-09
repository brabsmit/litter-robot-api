from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from src.alerts import evaluate_robot, AlertResult, PetAlertResult, PET_WARNING_HOURS, PET_URGENT_HOURS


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
