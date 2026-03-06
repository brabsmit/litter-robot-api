from datetime import datetime, timezone

from src.alerts import AlertResult
from src.email import format_alert_email


class TestFormatAlertEmail:
    def test_formats_subject_with_robot_name(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline",
            status="Offline",
            last_cycle_time=datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc),
        )
        subject, body = format_alert_email([alert])
        assert "Living Room" in subject
        assert "Alert" in subject or "alert" in subject.lower()

    def test_body_contains_reason(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline; Waste drawer is full",
            status="Offline",
            last_cycle_time=datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc),
        )
        _, body = format_alert_email([alert])
        assert "offline" in body.lower()
        assert "drawer" in body.lower()

    def test_body_contains_status(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline",
            status="Offline",
            last_cycle_time=datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc),
        )
        _, body = format_alert_email([alert])
        assert "Offline" in body

    def test_body_contains_last_cycle(self):
        cycle_time = datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc)
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline",
            status="Offline",
            last_cycle_time=cycle_time,
        )
        _, body = format_alert_email([alert])
        assert "2026" in body

    def test_no_last_cycle_shows_unknown(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="No cleaning cycles found",
            status="Ready",
            last_cycle_time=None,
        )
        _, body = format_alert_email([alert])
        assert "unknown" in body.lower() or "Unknown" in body

    def test_multiple_robots(self):
        alerts = [
            AlertResult("Upstairs", "Offline", "Offline", None),
            AlertResult("Downstairs", "Drawer full", "Drawer Full", None),
        ]
        subject, body = format_alert_email(alerts)
        assert "Upstairs" in body
        assert "Downstairs" in body

    def test_api_error_email(self):
        subject, body = format_alert_email([], api_error="Connection refused")
        assert "unable" in subject.lower() or "error" in subject.lower()
        assert "Connection refused" in body
