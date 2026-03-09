from datetime import datetime, timezone

from src.alerts import AlertResult, PetAlertResult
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


class TestPetAlertEmail:
    def test_pet_warning_subject(self):
        pet_alerts = [
            PetAlertResult("Biggie", "WARNING", "No visits in 17 hours", 17.0, 0, 2.5)
        ]
        subject, body = format_alert_email([], pet_alerts=pet_alerts)
        assert "Warning" in subject or "WARNING" in subject
        assert "Biggie" in subject

    def test_pet_urgent_subject(self):
        pet_alerts = [
            PetAlertResult("Smalls", "URGENT", "No visits in 21 hours", 21.0, 0, 2.5)
        ]
        subject, body = format_alert_email([], pet_alerts=pet_alerts)
        assert "URGENT" in subject
        assert "Smalls" in subject

    def test_pet_alert_body_contains_details(self):
        pet_alerts = [
            PetAlertResult("Biggie", "WARNING", "No visits in 17 hours", 17.0, 0, 2.5)
        ]
        _, body = format_alert_email([], pet_alerts=pet_alerts)
        assert "Biggie" in body
        assert "17" in body
        assert "2.5" in body

    def test_mixed_robot_and_pet_alerts(self):
        robot_alerts = [
            AlertResult("Living Room", "Drawer full", "Drawer Full", None)
        ]
        pet_alerts = [
            PetAlertResult("Smalls", "URGENT", "No visits in 21 hours", 21.0, 0, 2.5)
        ]
        subject, body = format_alert_email(robot_alerts, pet_alerts=pet_alerts)
        assert "URGENT" in subject
        assert "Living Room" in body
        assert "Smalls" in body

    def test_urgent_tier_takes_priority_in_subject(self):
        pet_alerts = [
            PetAlertResult("Biggie", "WARNING", "Frequency drop", 10.0, 1, 3.0),
            PetAlertResult("Smalls", "URGENT", "No visits in 21 hours", 21.0, 0, 2.5),
        ]
        subject, _ = format_alert_email([], pet_alerts=pet_alerts)
        assert "URGENT" in subject

    def test_spike_alert_body_contains_details(self):
        pet_alerts = [
            PetAlertResult(
                "Biggie", "URGENT",
                "Frequency spike: 7 visits in 24h vs 2.0 avg/day "
                "(possible straining/blockage); corroborated by stable weight across visits",
                0.5, 7, 2.0,
            )
        ]
        subject, body = format_alert_email([], pet_alerts=pet_alerts)
        assert "URGENT" in subject
        assert "Biggie" in subject
        assert "spike" in body.lower()
        assert "straining" in body.lower()
        assert "stable weight" in body.lower()
