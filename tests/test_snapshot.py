import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from src.alerts import PetAlertResult, PetStats
from src.snapshot import build_snapshot


def _make_robot(name="Living Room", online=True, drawer=45, litter=80, cycles=1234):
    robot = MagicMock()
    robot.name = name
    robot.is_online = online
    robot.waste_drawer_level = drawer
    robot.litter_level = litter
    robot.cycle_count = cycles
    robot.status_text = "Ready"
    return robot


def _make_activity(hours_ago, action="Clean Cycle Complete"):
    a = MagicMock()
    a.timestamp = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    a.action = action
    return a


def _stats(name="Smalls", weight=13.6, visits=4, avg=3.5, hours=2.0):
    return PetStats(
        pet_name=name,
        weight_lbs=weight,
        visits_24h=visits,
        avg_daily_visits_7d=avg,
        hours_since_last_visit=hours,
    )


def _alert(name="Smalls", tier="WARNING", reason="Frequency drop"):
    return PetAlertResult(
        pet_name=name,
        tier=tier,
        reason=reason,
        hours_since_last_visit=2.0,
        visits_24h=4,
        avg_daily_visits_7d=3.5,
    )


class TestBuildSnapshot:
    def test_robot_fields_mapped(self):
        robot = _make_robot()
        activity = _make_activity(hours_ago=2)
        snap = build_snapshot([(robot, [activity])], [], [])
        assert snap["robot"]["name"] == "Living Room"
        assert snap["robot"]["online"] is True
        assert snap["robot"]["drawer_full_pct"] == 45
        assert snap["robot"]["litter_level_pct"] == 80
        assert snap["robot"]["cycle_count"] == 1234
        assert snap["robot"]["status"] == "Ready"
        assert snap["robot"]["last_clean_cycle"] == activity.timestamp.isoformat()

    def test_no_robots_gives_empty_robot(self):
        snap = build_snapshot([], [], [])
        assert snap["robot"] == {}
        assert snap["cats"] == []

    def test_no_clean_cycle_gives_null(self):
        robot = _make_robot()
        snap = build_snapshot([(robot, [])], [], [])
        assert snap["robot"]["last_clean_cycle"] is None

    def test_healthy_cat_is_ok(self):
        snap = build_snapshot([], [_stats(name="Biggie", weight=12.8)], [])
        assert snap["cats"] == [
            {
                "name": "Biggie",
                "weight_lbs": 12.8,
                "visits_24h": 4,
                "avg_visits_7d": 3.5,
                "alert_level": "OK",
                "alert_reason": None,
            }
        ]

    def test_alerting_cat_carries_tier_and_reason(self):
        snap = build_snapshot(
            [], [_stats(name="Smalls")], [_alert(name="Smalls", tier="WARNING")]
        )
        assert snap["cats"][0]["alert_level"] == "WARNING"
        assert snap["cats"][0]["alert_reason"] == "Frequency drop"

    def test_worst_alert_wins(self):
        alerts = [
            _alert(name="Smalls", tier="WARNING", reason="Frequency drop"),
            _alert(name="Smalls", tier="URGENT", reason="Frequency spike"),
        ]
        snap = build_snapshot([], [_stats(name="Smalls")], alerts)
        assert snap["cats"][0]["alert_level"] == "URGENT"
        assert snap["cats"][0]["alert_reason"] == "Frequency spike"

    def test_null_weight_preserved(self):
        snap = build_snapshot([], [_stats(name="Smalls", weight=None)], [])
        assert snap["cats"][0]["weight_lbs"] is None

    def test_none_status_text_gives_null(self):
        robot = _make_robot()
        robot.status_text = None
        snap = build_snapshot([(robot, [])], [], [])
        assert snap["robot"]["status"] is None


from src.snapshot import post_snapshot


class TestPostSnapshot:
    def _urlopen_response(self, status=201):
        resp = MagicMock()
        resp.status = status
        resp.__enter__ = lambda s: resp
        resp.__exit__ = MagicMock(return_value=False)
        return resp

    def test_posts_to_rest_endpoint_with_auth_headers(self):
        with patch("src.snapshot.urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.return_value = self._urlopen_response(201)
            ok = post_snapshot(
                "https://abc.supabase.co", "service-key", {"robot": {}, "cats": []}
            )
        assert ok is True
        req = mock_urlopen.call_args[0][0]
        assert req.full_url == "https://abc.supabase.co/rest/v1/litter_snapshots"
        assert req.get_method() == "POST"
        # urllib capitalizes header names
        assert req.get_header("Apikey") == "service-key"
        assert req.get_header("Authorization") == "Bearer service-key"
        assert json.loads(req.data.decode()) == {"robot": {}, "cats": []}

    def test_trailing_slash_normalized(self):
        with patch("src.snapshot.urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.return_value = self._urlopen_response(201)
            post_snapshot("https://abc.supabase.co/", "k", {"robot": {}, "cats": []})
        req = mock_urlopen.call_args[0][0]
        assert req.full_url == "https://abc.supabase.co/rest/v1/litter_snapshots"

    def test_network_error_propagates(self):
        import pytest

        with patch("src.snapshot.urllib.request.urlopen", side_effect=OSError("boom")):
            with pytest.raises(OSError):
                post_snapshot("https://abc.supabase.co", "k", {"robot": {}, "cats": []})
