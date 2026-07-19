import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.handler import handler


@pytest.fixture
def mock_ssm():
    with patch("src.handler.ssm") as mock:
        mock.get_parameter.side_effect = lambda Name, WithDecryption=False: {
            "/litter-robot/whisker-username": {
                "Parameter": {"Value": "user@example.com"}
            },
            "/litter-robot/whisker-password": {
                "Parameter": {"Value": "secret123"}
            },
            "/litter-robot/alert-email-from": {
                "Parameter": {"Value": "from@example.com"}
            },
            "/litter-robot/alert-email-to": {
                "Parameter": {"Value": "to@example.com"}
            },
            "/litter-robot/supabase-url": {
                "Parameter": {"Value": "https://abc.supabase.co"}
            },
            "/litter-robot/supabase-service-key": {
                "Parameter": {"Value": "service-key"}
            },
        }[Name]
        yield mock


@pytest.fixture
def mock_ses():
    with patch("src.handler.ses") as mock:
        yield mock


@pytest.fixture(autouse=True)
def mock_post_snapshot():
    with patch("src.handler.post_snapshot") as mock:
        mock.return_value = True
        yield mock


@pytest.fixture
def mock_account():
    with patch("src.handler.Account") as MockAccount:
        account = AsyncMock()
        MockAccount.return_value = account

        robot = MagicMock()
        robot.name = "Living Room"
        robot.status_text = "Ready"
        robot.is_waste_drawer_full = False
        robot.is_online = True
        robot.last_seen = datetime.now(timezone.utc)

        now = datetime.now(timezone.utc)
        activity = MagicMock()
        activity.timestamp = now - timedelta(hours=2)
        activity.action = "Clean Cycle Complete"
        robot.get_activity_history = AsyncMock(return_value=[activity])

        account.robots = [robot]
        account.pets = []
        yield account, robot


class TestHandler:
    def test_healthy_robot_no_email(self, mock_ssm, mock_ses, mock_account):
        result = handler({}, {})
        assert result["statusCode"] == 200
        assert "no alerts" in result["body"].lower()
        mock_ses.send_email.assert_not_called()

    def test_offline_robot_sends_email(self, mock_ssm, mock_ses, mock_account):
        account, robot = mock_account
        robot.is_online = False
        robot.status_text = "Offline"

        result = handler({}, {})
        assert result["statusCode"] == 200
        mock_ses.send_email.assert_called_once()
        call_args = mock_ses.send_email.call_args
        assert "to@example.com" in call_args[1]["Destination"]["ToAddresses"]

    def test_api_failure_sends_error_email(self, mock_ssm, mock_ses):
        with patch("src.handler.Account") as MockAccount:
            account = AsyncMock()
            account.connect.side_effect = Exception("Auth failed")
            MockAccount.return_value = account

            result = handler({}, {})
            assert result["statusCode"] == 200
            mock_ses.send_email.assert_called_once()
            body = mock_ses.send_email.call_args[1]["Message"]["Body"]["Text"]["Data"]
            assert "Auth failed" in body

    def test_api_failure_retries_once(self, mock_ssm, mock_ses):
        with patch("src.handler.Account") as MockAccount:
            account = AsyncMock()
            account.connect.side_effect = Exception("Timeout")
            MockAccount.return_value = account

            handler({}, {})
            assert account.connect.call_count == 2


class TestHandlerPetAlerts:
    def test_pet_urgent_sends_email(self, mock_ssm, mock_ses, mock_account):
        account, robot = mock_account

        pet = MagicMock()
        pet.name = "Biggie"
        pet.is_active = True
        pet.weight_history = []
        pet.fetch_weight_history = AsyncMock(return_value=[])
        account.pets = [pet]

        result = handler({}, {})
        assert result["statusCode"] == 200
        mock_ses.send_email.assert_called_once()
        body = mock_ses.send_email.call_args[1]["Message"]["Body"]["Text"]["Data"]
        assert "Biggie" in body

    def test_healthy_pets_no_email(self, mock_ssm, mock_ses, mock_account):
        account, robot = mock_account

        now = datetime.now(timezone.utc)
        pet = MagicMock()
        pet.name = "Smalls"
        pet.is_active = True
        weight = MagicMock()
        weight.timestamp = now - timedelta(hours=2)
        weight.weight = 13.7
        pet.weight_history = [weight]
        pet.fetch_weight_history = AsyncMock(return_value=[weight])
        account.pets = [pet]

        result = handler({}, {})
        mock_ses.send_email.assert_not_called()

    def test_pet_frequency_spike_sends_email(self, mock_ssm, mock_ses, mock_account):
        account, robot = mock_account
        now = datetime.now(timezone.utc)

        pet = MagicMock()
        pet.name = "Biggie"
        pet.is_active = True

        # Build history: 2/day baseline for 6 days + 10 visits today (spike)
        history = []
        for day in range(1, 7):
            for hour_offset in [8, 20]:
                history.append(MagicMock(
                    timestamp=now - timedelta(days=day, hours=hour_offset),
                    weight=13.3,
                ))
        for hour in range(1, 11):
            history.append(MagicMock(
                timestamp=now - timedelta(hours=hour),
                weight=13.3,
            ))

        pet.weight_history = history
        pet.fetch_weight_history = AsyncMock(return_value=history)
        account.pets = [pet]

        result = handler({}, {})
        assert result["statusCode"] == 200
        mock_ses.send_email.assert_called_once()
        body = mock_ses.send_email.call_args[1]["Message"]["Body"]["Text"]["Data"]
        assert "spike" in body.lower()
        assert "Biggie" in body

    def test_both_robot_and_pet_alerts(self, mock_ssm, mock_ses, mock_account):
        account, robot = mock_account
        robot.is_online = False
        robot.status_text = "Offline"

        pet = MagicMock()
        pet.name = "Smalls"
        pet.is_active = True
        pet.weight_history = []
        pet.fetch_weight_history = AsyncMock(return_value=[])
        account.pets = [pet]

        result = handler({}, {})
        mock_ses.send_email.assert_called_once()
        body = mock_ses.send_email.call_args[1]["Message"]["Body"]["Text"]["Data"]
        assert "Smalls" in body
        assert "Living Room" in body or "offline" in body.lower()


class TestHandlerSnapshot:
    def test_snapshot_posted_on_healthy_run(
        self, mock_ssm, mock_ses, mock_account, mock_post_snapshot
    ):
        result = handler({}, {})
        assert result["statusCode"] == 200
        mock_post_snapshot.assert_called_once()
        url, key, snapshot = mock_post_snapshot.call_args[0]
        assert url == "https://abc.supabase.co"
        assert key == "service-key"
        assert snapshot["robot"]["name"] == "Living Room"
        assert snapshot["cats"] == []

    def test_snapshot_posted_even_when_alerting(
        self, mock_ssm, mock_ses, mock_account, mock_post_snapshot
    ):
        account, robot = mock_account
        robot.is_online = False
        robot.status_text = "Offline"
        handler({}, {})
        mock_ses.send_email.assert_called_once()
        mock_post_snapshot.assert_called_once()

    def test_snapshot_failure_does_not_block_email_or_result(
        self, mock_ssm, mock_ses, mock_account, mock_post_snapshot
    ):
        mock_post_snapshot.side_effect = OSError("supabase down")
        account, robot = mock_account
        robot.is_online = False
        robot.status_text = "Offline"
        result = handler({}, {})
        assert result["statusCode"] == 200
        mock_ses.send_email.assert_called_once()

    def test_api_failure_skips_snapshot(self, mock_ssm, mock_ses, mock_post_snapshot):
        with patch("src.handler.Account") as MockAccount:
            account = AsyncMock()
            account.connect.side_effect = Exception("Auth failed")
            MockAccount.return_value = account
            handler({}, {})
        mock_post_snapshot.assert_not_called()

    def test_snapshot_includes_pet_stats(
        self, mock_ssm, mock_ses, mock_account, mock_post_snapshot
    ):
        account, robot = mock_account
        now = datetime.now(timezone.utc)
        pet = MagicMock()
        pet.name = "Smalls"
        pet.is_active = True
        history = []
        for hours in [2, 8, 14]:
            m = MagicMock()
            m.timestamp = now - timedelta(hours=hours)
            m.weight = 13.6
            history.append(m)
        pet.weight_history = history
        pet.fetch_weight_history = AsyncMock(return_value=history)
        account.pets = [pet]

        handler({}, {})
        snapshot = mock_post_snapshot.call_args[0][2]
        assert snapshot["cats"][0]["name"] == "Smalls"
        assert snapshot["cats"][0]["weight_lbs"] == 13.6
        assert snapshot["cats"][0]["alert_level"] == "OK"

    def test_snapshot_build_failure_does_not_block_alerts(
        self, mock_ssm, mock_ses, mock_account, mock_post_snapshot
    ):
        account, robot = mock_account
        robot.is_online = False
        robot.status_text = "Offline"
        with patch("src.handler.build_snapshot", side_effect=RuntimeError("boom")):
            result = handler({}, {})
        assert result["statusCode"] == 200
        mock_ses.send_email.assert_called_once()
        # Falls back to an empty snapshot rather than skipping the post
        assert mock_post_snapshot.call_args[0][2] == {"robot": {}, "cats": []}

    def test_http_error_body_logged(self, mock_ssm, mock_ses, mock_account, mock_post_snapshot, caplog):
        import io
        import logging
        import urllib.error

        mock_post_snapshot.side_effect = urllib.error.HTTPError(
            "https://abc.supabase.co/rest/v1/litter_snapshots", 400, "Bad Request",
            None, io.BytesIO(b'{"message":"column cats does not exist"}')
        )
        with caplog.at_level(logging.WARNING, logger="src.handler"):
            result = handler({}, {})
        assert result["statusCode"] == 200
        assert "column cats does not exist" in caplog.text
