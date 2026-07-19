# Kitties Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The 3-hourly Litter Robot Lambda writes usage snapshots to Supabase, and a new owner-only "Kitties" tab in life-milestones charts visit frequency, weight trends, health status, and robot status.

**Architecture:** One writer, one table, one reader. The existing Python Lambda (litter-robot-api) gains a snapshot module that POSTs `{robot, cats}` JSONB to a Supabase `litter_snapshots` table after each evaluation run; email alerting is untouched and never blocked by snapshot failures. The life-milestones Next.js app gains a `/kitties` route following the `/house` pattern, reading the last 30 days of snapshots via a server action and rendering recharts panels.

**Tech Stack:** Python 3.12 / pytest / stdlib urllib (litter-robot-api); Next.js App Router / Supabase / recharts 3.8 / node:test via tsx (life-milestones).

**Spec:** `docs/plans/2026-07-19-kitties-dashboard-design.md` (litter-robot-api repo)

## Global Constraints

- Two repos: Tasks 1–4 in `/Users/bryan/Documents/GitHub/litter-robot-api`, Tasks 5–9 in `/Users/bryan/Documents/GitHub/life-milestones`. Every file path below is relative to its task's repo root.
- Snapshot failures must NEVER raise past the Lambda handler's alert flow — log at WARNING and continue.
- No new Python runtime dependencies (stdlib `urllib` only). No new npm dependencies (recharts 3.8 already installed).
- Cat series colors are fixed per entity and CVD-validated: **Smalls `#4f46e5` (indigo-600), Biggie `#0d9488` (teal-600)**. Never reassign or cycle; unknown cats get `#57534e` (stone-600). Status chips (OK emerald / WARNING amber / URGENT red) always carry a text label, never color alone.
- One y-axis per chart. Legends present on both charts (2 series).
- Existing `evaluate_pet()` behavior and its tests must remain unchanged and green.
- Python tests: `python -m pytest tests/ -v` (run from litter-robot-api root, `.venv` active). TS tests: `npm run test:lib` (from life-milestones root).
- Commit after every task; litter-robot-api commits on `main`, life-milestones follows its existing single-branch flow.

---

### Task 1: PetStats + `evaluate_pet_with_stats` refactor (litter-robot-api)

**Files:**
- Modify: `src/alerts.py`
- Test: `tests/test_alerts.py` (append new test class)

**Interfaces:**
- Consumes: existing `evaluate_pet(pet)`, `PetAlertResult`
- Produces: `PetStats` dataclass with fields `pet_name: str`, `weight_lbs: float | None`, `visits_24h: int`, `avg_daily_visits_7d: float`, `hours_since_last_visit: float | None`; `async evaluate_pet_with_stats(pet) -> tuple[PetStats | None, list[PetAlertResult]]` (Task 2's `build_snapshot` consumes `PetStats`; Task 4's handler calls `evaluate_pet_with_stats`)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_alerts.py` (it already imports `asyncio`, `MagicMock`, `AsyncMock`, `datetime`, `timedelta`, `timezone`, and has `_make_pet` / `_make_weight_measurement` helpers). Add `PetStats` and `evaluate_pet_with_stats` to the existing `from src.alerts import ...` line at the top of the file.

```python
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
```

Note on `test_healthy_pet_returns_stats_and_no_alerts`: `visits_24h` counts history entries in the last 24h — all 3 mock measurements qualify.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_alerts.py::TestEvaluatePetWithStats -v`
Expected: FAIL / ERROR with `ImportError: cannot import name 'PetStats'`

- [ ] **Step 3: Implement**

In `src/alerts.py`, add after the `PetAlertResult` dataclass:

```python
@dataclass
class PetStats:
    """Usage stats for a pet, computed for every active cat (alerting or not)."""

    pet_name: str
    weight_lbs: float | None
    visits_24h: int
    avg_daily_visits_7d: float
    hours_since_last_visit: float | None
```

Then rename the existing `evaluate_pet` body into `evaluate_pet_with_stats` and make `evaluate_pet` a delegate. The full replacement for the current `async def evaluate_pet(pet)` (keep everything above it unchanged):

```python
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

    # ... [KEEP the entire existing alert logic here verbatim: zero-visit
    #      alerts, frequency drop, frequency spike — every `alerts.append(...)`
    #      block from the current evaluate_pet body, unchanged] ...

    return stats, alerts


async def evaluate_pet(pet) -> list[PetAlertResult]:
    """Evaluate a pet's litter box usage and return alerts for anomalies."""
    _, alerts = await evaluate_pet_with_stats(pet)
    return alerts
```

The `# ... KEEP ...` marker means: the alert blocks currently in `evaluate_pet` between the metrics calculation and `return alerts` move verbatim into `evaluate_pet_with_stats`. No alert logic changes.

- [ ] **Step 4: Run the full alert suite**

Run: `python -m pytest tests/test_alerts.py -v`
Expected: ALL PASS — new `TestEvaluatePetWithStats` tests plus every pre-existing test (the delegate keeps `evaluate_pet` behavior identical).

- [ ] **Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "refactor: extract PetStats so healthy cats produce usage data"
```

---

### Task 2: `build_snapshot` (litter-robot-api)

**Files:**
- Create: `src/snapshot.py`
- Create: `tests/test_snapshot.py`

**Interfaces:**
- Consumes: `PetStats`, `PetAlertResult`, `_get_last_cycle_time` from `src.alerts` (Task 1)
- Produces: `build_snapshot(robots: list[tuple], pet_stats: list[PetStats], pet_alerts: list[PetAlertResult]) -> dict` where `robots` is a list of `(robot, activities)` pairs. Returns `{"robot": {...} | {}, "cats": [...]}` matching the spec payload. (Task 3 adds `post_snapshot` to this module; Task 4's handler calls both.)

- [ ] **Step 1: Write the failing tests**

Create `tests/test_snapshot.py`:

```python
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_snapshot.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.snapshot'`

- [ ] **Step 3: Implement**

Create `src/snapshot.py`:

```python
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
            "status": str(robot.status_text),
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
```

(`json` and `urllib.request` are imported now because Task 3 adds `post_snapshot` to this file; if the linter complains about unused imports at this point, that resolves in Task 3.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_snapshot.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```bash
git add src/snapshot.py tests/test_snapshot.py
git commit -m "feat: add build_snapshot payload assembly for dashboard"
```

---

### Task 3: `post_snapshot` (litter-robot-api)

**Files:**
- Modify: `src/snapshot.py`
- Test: `tests/test_snapshot.py` (append)

**Interfaces:**
- Consumes: nothing new
- Produces: `post_snapshot(supabase_url: str, service_key: str, snapshot: dict) -> bool` — POSTs one row to `{supabase_url}/rest/v1/litter_snapshots`; returns True on 2xx; raises on network/HTTP errors (caller handles). Task 4's handler wraps it in `_post_snapshot_safe`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_snapshot.py` (add `json` and `patch` imports at the top: `from unittest.mock import MagicMock, patch` and `import json`):

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_snapshot.py::TestPostSnapshot -v`
Expected: FAIL with `ImportError: cannot import name 'post_snapshot'`

- [ ] **Step 3: Implement**

Append to `src/snapshot.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_snapshot.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```bash
git add src/snapshot.py tests/test_snapshot.py
git commit -m "feat: add post_snapshot Supabase REST writer"
```

---

### Task 4: Handler integration + docs (litter-robot-api)

**Files:**
- Modify: `src/handler.py`
- Modify: `tests/test_handler.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: `evaluate_pet_with_stats` (Task 1), `build_snapshot` + `post_snapshot` (Tasks 2–3)
- Produces: `_check_robots_and_pets() -> tuple[list, list, dict]` now returns `(robot_alerts, pet_alerts, snapshot)`; new module-level `_post_snapshot_safe(snapshot: dict) -> None`; two new SSM parameters `/litter-robot/supabase-url` (String) and `/litter-robot/supabase-service-key` (SecureString). No CDK change — the existing IAM policy already grants `ssm:GetParameter` on `/litter-robot/*`.

- [ ] **Step 1: Update test fixtures and write the failing tests**

In `tests/test_handler.py`:

(a) Add the two SSM params to the `mock_ssm` fixture's dict (after the alert-email-to entry):

```python
            "/litter-robot/supabase-url": {
                "Parameter": {"Value": "https://abc.supabase.co"}
            },
            "/litter-robot/supabase-service-key": {
                "Parameter": {"Value": "service-key"}
            },
```

(b) Add an autouse fixture (after the existing fixtures) so no test ever attempts a real HTTP POST:

```python
@pytest.fixture(autouse=True)
def mock_post_snapshot():
    with patch("src.handler.post_snapshot") as mock:
        mock.return_value = True
        yield mock
```

(c) Append a new test class:

```python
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
```

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `python -m pytest tests/test_handler.py -v`
Expected: `TestHandlerSnapshot` tests FAIL (`AttributeError: <module 'src.handler'> does not have the attribute 'post_snapshot'` from the autouse patch); pre-existing tests may also error for the same reason — that's expected until Step 3.

- [ ] **Step 3: Implement handler changes**

In `src/handler.py`:

(a) Replace the imports of alert/email helpers:

```python
from src.alerts import evaluate_robot, evaluate_pet_with_stats
from src.email import format_alert_email
from src.snapshot import build_snapshot, post_snapshot
```

(b) Replace `_check_robots_and_pets` with:

```python
async def _check_robots_and_pets() -> tuple[list, list, dict]:
    """Connect to Whisker API and evaluate all robots and pets.
    Returns (robot_alerts, pet_alerts, snapshot).
    """
    username = _get_param("/litter-robot/whisker-username", decrypt=True)
    password = _get_param("/litter-robot/whisker-password", decrypt=True)

    account = Account()
    try:
        await account.connect(
            username=username, password=password, load_robots=True, load_pets=True
        )

        robot_alerts = []
        robot_pairs = []
        for robot in account.robots:
            activities = await robot.get_activity_history(limit=100)
            robot_pairs.append((robot, activities))
            result = evaluate_robot(robot, activities)
            if result is not None:
                robot_alerts.append(result)

        pet_alerts = []
        pet_stats = []
        for pet in account.pets:
            stats, results = await evaluate_pet_with_stats(pet)
            if stats is not None:
                pet_stats.append(stats)
            pet_alerts.extend(results)

        snapshot = build_snapshot(robot_pairs, pet_stats, pet_alerts)
        return robot_alerts, pet_alerts, snapshot
    finally:
        await account.disconnect()
```

(c) Add after `_send_email`:

```python
def _post_snapshot_safe(snapshot: dict) -> None:
    """Post the dashboard snapshot; failures are logged, never raised.
    Email alerting must not depend on the dashboard being reachable."""
    try:
        url = _get_param("/litter-robot/supabase-url")
        key = _get_param("/litter-robot/supabase-service-key", decrypt=True)
        post_snapshot(url, key, snapshot)
    except Exception as e:
        logger.warning("Snapshot post failed (non-fatal): %s", e)
```

(d) Replace `handler` with:

```python
def handler(event, context):
    """Lambda entry point."""
    last_error = None
    for attempt in range(2):
        try:
            robot_alerts, pet_alerts, snapshot = asyncio.run(_check_robots_and_pets())
            last_error = None
            break
        except Exception as e:
            logger.warning("Attempt %d failed: %s", attempt + 1, e)
            last_error = str(e)

    if last_error:
        subject, body = format_alert_email([], api_error=last_error)
        _send_email(subject, body)
        return {"statusCode": 200, "body": f"API error, alert sent: {last_error}"}

    if robot_alerts or pet_alerts:
        subject, body = format_alert_email(robot_alerts, pet_alerts=pet_alerts)
        _send_email(subject, body)
        result = {"statusCode": 200, "body": f"Alerts sent for {len(robot_alerts)} robot(s), {len(pet_alerts)} pet(s)"}
    else:
        logger.info("All robots and pets healthy, no alerts.")
        result = {"statusCode": 200, "body": "No alerts, all robots and pets healthy"}

    _post_snapshot_safe(snapshot)
    return result
```

(Email sends before the snapshot POST; a snapshot failure can only ever follow a successful alert path.)

- [ ] **Step 4: Run the full Python suite**

Run: `python -m pytest tests/ -v`
Expected: ALL PASS

- [ ] **Step 5: Update README**

In `README.md`, append to the SSM setup block in "Setup" step 2:

```bash
aws ssm put-parameter --name "/litter-robot/supabase-url" --value "https://YOUR-PROJECT.supabase.co" --type String
aws ssm put-parameter --name "/litter-robot/supabase-service-key" --value "YOUR-SERVICE-ROLE-KEY" --type SecureString
```

And add a short section after "Per-Cat Health Alerts":

```markdown
### Dashboard Snapshots

Each run also writes a usage snapshot (per-cat visits, weights, alert levels; robot status) to a Supabase `litter_snapshots` table, feeding the Kitties tab in life-milestones. Snapshot failures are logged and never block alerting.
```

- [ ] **Step 6: Commit**

```bash
git add src/handler.py tests/test_handler.py README.md
git commit -m "feat: post dashboard snapshot to Supabase after each run"
```

---

### Task 5: Supabase migration (life-milestones)

**Files:**
- Create: `supabase/migration-kitties.sql`

**Interfaces:**
- Produces: `litter_snapshots` table (`id UUID`, `created_at TIMESTAMPTZ`, `robot JSONB`, `cats JSONB`) — written by the Lambda (Task 4), read by `getLitterSnapshots` (Task 7).

- [ ] **Step 1: Write the migration**

Create `supabase/migration-kitties.sql`:

```sql
-- Kitties dashboard (/kitties): litter robot usage snapshots.
-- Written every 3h by the litter-robot-api Lambda via the REST API
-- (service role key); read by the Kitties tab.
-- Apply via the Supabase dashboard SQL editor (project convention — migrations are not auto-run).

CREATE TABLE litter_snapshots (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at TIMESTAMPTZ DEFAULT NOW(),
  robot JSONB NOT NULL,
  cats JSONB NOT NULL
);

CREATE INDEX litter_snapshots_created_at_idx ON litter_snapshots (created_at DESC);

-- RLS (same allow-all pattern as existing tables, see migration-homebuying.sql)
ALTER TABLE litter_snapshots ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Allow all" ON litter_snapshots FOR ALL USING (true) WITH CHECK (true);
```

- [ ] **Step 2: Verify the RLS comment matches project convention**

Run: `grep -A2 "RLS" supabase/migration-homebuying.sql | head -8`
Expected: an allow-all policy pattern; if the exact `CREATE POLICY` phrasing differs, match it verbatim.

- [ ] **Step 3: Commit**

```bash
git add supabase/migration-kitties.sql
git commit -m "feat: add litter_snapshots migration for kitties dashboard"
```

(Applying the migration in the Supabase dashboard is a manual deployment step — Task 10.)

---

### Task 6: `lib/kitties.ts` aggregation + tests (life-milestones)

**Files:**
- Create: `lib/kitties.ts`
- Create: `lib/kitties.test.ts`

**Interfaces:**
- Consumes: nothing (pure module)
- Produces (consumed by Tasks 7–9):
  - types `RobotStatus`, `CatStat`, `LitterSnapshotRow`, `DailyPoint`
  - `latestSnapshot(rows: LitterSnapshotRow[]): LitterSnapshotRow | null`
  - `dailyCatSeries(rows: LitterSnapshotRow[], field: 'visits_24h' | 'weight_lbs'): { series: DailyPoint[]; catNames: string[] }`
  - constants `CAT_COLORS`, `FALLBACK_CAT_COLOR`, `WEIGHT_BASELINES`, `LEVEL_STYLES`

- [ ] **Step 1: Write the failing tests**

Create `lib/kitties.test.ts`:

```typescript
import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { latestSnapshot, dailyCatSeries, CAT_COLORS, WEIGHT_BASELINES, type LitterSnapshotRow } from './kitties'

function row(created_at: string, cats: Array<{ name: string; visits_24h: number; weight_lbs: number | null }>): LitterSnapshotRow {
  return {
    id: created_at,
    created_at,
    robot: { name: 'Living Room', online: true },
    cats: cats.map((c) => ({
      name: c.name,
      weight_lbs: c.weight_lbs,
      visits_24h: c.visits_24h,
      avg_visits_7d: 3.5,
      alert_level: 'OK' as const,
      alert_reason: null,
    })),
  }
}

describe('latestSnapshot', () => {
  it('returns the row with the max created_at regardless of input order', () => {
    const rows = [
      row('2026-07-19T09:00:00Z', []),
      row('2026-07-19T03:00:00Z', []),
    ]
    assert.equal(latestSnapshot(rows)?.created_at, '2026-07-19T09:00:00Z')
  })

  it('returns null for empty input', () => {
    assert.equal(latestSnapshot([]), null)
  })
})

describe('dailyCatSeries', () => {
  it('keeps only the last snapshot of each UTC day', () => {
    const rows = [
      row('2026-07-18T03:00:00Z', [{ name: 'Smalls', visits_24h: 2, weight_lbs: 13.5 }]),
      row('2026-07-18T21:00:00Z', [{ name: 'Smalls', visits_24h: 4, weight_lbs: 13.6 }]),
      row('2026-07-19T09:00:00Z', [{ name: 'Smalls', visits_24h: 3, weight_lbs: 13.7 }]),
    ]
    const { series } = dailyCatSeries(rows, 'visits_24h')
    assert.deepEqual(series, [
      { date: '2026-07-18', Smalls: 4 },
      { date: '2026-07-19', Smalls: 3 },
    ])
  })

  it('emits one column per cat and null when a cat is missing from a row', () => {
    const rows = [
      row('2026-07-18T21:00:00Z', [
        { name: 'Smalls', visits_24h: 4, weight_lbs: 13.6 },
        { name: 'Biggie', visits_24h: 3, weight_lbs: 12.8 },
      ]),
      row('2026-07-19T09:00:00Z', [{ name: 'Smalls', visits_24h: 3, weight_lbs: 13.7 }]),
    ]
    const { series, catNames } = dailyCatSeries(rows, 'visits_24h')
    assert.deepEqual(catNames, ['Biggie', 'Smalls'])
    assert.deepEqual(series[1], { date: '2026-07-19', Smalls: 3, Biggie: null })
  })

  it('extracts weight_lbs when asked', () => {
    const rows = [row('2026-07-19T09:00:00Z', [{ name: 'Biggie', visits_24h: 3, weight_lbs: 12.8 }])]
    const { series } = dailyCatSeries(rows, 'weight_lbs')
    assert.deepEqual(series, [{ date: '2026-07-19', Biggie: 12.8 }])
  })

  it('handles empty rows and null cats arrays', () => {
    assert.deepEqual(dailyCatSeries([], 'visits_24h'), { series: [], catNames: [] })
    const nullCats = { ...row('2026-07-19T09:00:00Z', []), cats: null }
    assert.deepEqual(dailyCatSeries([nullCats], 'visits_24h').series, [{ date: '2026-07-19' }])
  })
})

describe('constants', () => {
  it('assigns fixed colors to both cats', () => {
    assert.equal(CAT_COLORS.Smalls, '#4f46e5')
    assert.equal(CAT_COLORS.Biggie, '#0d9488')
  })

  it('carries the 2026-06-15 weight baselines', () => {
    assert.equal(WEIGHT_BASELINES.Smalls, 13.6)
    assert.equal(WEIGHT_BASELINES.Biggie, 12.8)
  })
})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm run test:lib`
Expected: FAIL — `Cannot find module './kitties'` (other lib tests still pass)

- [ ] **Step 3: Implement**

Create `lib/kitties.ts`:

```typescript
// Types and pure aggregation for the Kitties dashboard (/kitties).
// Snapshot rows are written every 3h by the litter-robot-api Lambda.

export interface RobotStatus {
  name: string | null
  online: boolean | null
  drawer_full_pct: number | null
  litter_level_pct: number | null
  cycle_count: number | null
  last_clean_cycle: string | null
  status: string | null
}

export interface CatStat {
  name: string
  weight_lbs: number | null
  visits_24h: number
  avg_visits_7d: number
  alert_level: 'OK' | 'WARNING' | 'URGENT'
  alert_reason: string | null
}

export interface LitterSnapshotRow {
  id: string
  created_at: string
  robot: Partial<RobotStatus> | null
  cats: CatStat[] | null
}

// Fixed series color per cat (CVD-validated pair on the app's light surface).
// Color follows the entity — never reassign or cycle.
export const CAT_COLORS: Record<string, string> = {
  Smalls: '#4f46e5', // indigo-600
  Biggie: '#0d9488', // teal-600
}
export const FALLBACK_CAT_COLOR = '#57534e' // stone-600

// Vet-recorded baselines, 2026-06-15.
export const WEIGHT_BASELINES: Record<string, number> = {
  Smalls: 13.6,
  Biggie: 12.8,
}

// Status chips always pair these with a text label — never color alone.
export const LEVEL_STYLES: Record<CatStat['alert_level'], string> = {
  OK: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  WARNING: 'bg-amber-50 text-amber-800 border-amber-200',
  URGENT: 'bg-red-50 text-red-700 border-red-200',
}

export function latestSnapshot(rows: LitterSnapshotRow[]): LitterSnapshotRow | null {
  if (!rows.length) return null
  return rows.reduce((a, b) => (a.created_at > b.created_at ? a : b))
}

export interface DailyPoint {
  date: string
  [cat: string]: string | number | null
}

/** One point per UTC day (last snapshot of the day wins), one key per cat. */
export function dailyCatSeries(
  rows: LitterSnapshotRow[],
  field: 'visits_24h' | 'weight_lbs'
): { series: DailyPoint[]; catNames: string[] } {
  const sorted = [...rows].sort((a, b) => a.created_at.localeCompare(b.created_at))
  const byDate = new Map<string, LitterSnapshotRow>()
  for (const r of sorted) byDate.set(r.created_at.slice(0, 10), r)

  const catNames = [...new Set(sorted.flatMap((r) => (r.cats ?? []).map((c) => c.name)))].sort()

  const series = [...byDate.entries()].map(([date, r]) => {
    const point: DailyPoint = { date }
    for (const name of catNames) {
      const cat = (r.cats ?? []).find((c) => c.name === name)
      point[name] = cat ? cat[field] : null
    }
    return point
  })
  return { series, catNames }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `npm run test:lib`
Expected: ALL PASS (new kitties tests plus all existing lib tests)

- [ ] **Step 5: Commit**

```bash
git add lib/kitties.ts lib/kitties.test.ts
git commit -m "feat: add kitties snapshot types and aggregation helpers"
```

---

### Task 7: `getLitterSnapshots` server action (life-milestones)

**Files:**
- Modify: `app/actions.ts` (append at end of file)

**Interfaces:**
- Consumes: `LitterSnapshotRow` type (Task 6), existing `createSupabaseClient` already imported in `actions.ts`
- Produces: `getLitterSnapshots(days?: number): Promise<LitterSnapshotRow[]>` — ascending by `created_at`, defaults to last 30 days, `[]` on error (consumed by Task 9's page)

- [ ] **Step 1: Implement**

Append to `app/actions.ts` (add `import type { LitterSnapshotRow } from '@/lib/kitties'` with the other imports at the top):

```typescript
export async function getLitterSnapshots(days = 30): Promise<LitterSnapshotRow[]> {
  const supabase = createSupabaseClient()
  const since = new Date(Date.now() - days * 86_400_000).toISOString()
  const { data, error } = await supabase
    .from('litter_snapshots')
    .select('*')
    .gte('created_at', since)
    .order('created_at', { ascending: true })
  // Degrade gracefully before the migration is applied (missing table -> empty state, not a 500).
  if (error) {
    console.error('[kitties] getLitterSnapshots failed:', error.message)
    return []
  }
  return (data as LitterSnapshotRow[]) ?? []
}
```

- [ ] **Step 2: Verify it compiles**

Run: `npx tsc --noEmit`
Expected: no new errors (pre-existing errors, if any, are unchanged — check with `git stash && npx tsc --noEmit` if unsure, then `git stash pop`)

- [ ] **Step 3: Commit**

```bash
git add app/actions.ts
git commit -m "feat: add getLitterSnapshots server action"
```

---

### Task 8: Sidebar nav item (life-milestones)

**Files:**
- Modify: `components/Sidebar.tsx` (the `navItems` array, after the `/house` entry)

**Interfaces:**
- Consumes: existing `navItems` structure `{href, label, icon}`
- Produces: nav entry `href: '/kitties'`, visible to owners only (the existing `visibleNavItems` filter already restricts non-owners to `/wedding` — no logic change needed). Task 9 creates the route it points to.

- [ ] **Step 1: Add the nav item**

In `components/Sidebar.tsx`, append to `navItems` after the "Our Home" entry:

```tsx
  {
    href: '/kitties',
    label: 'Kitties',
    icon: (
      <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M5.25 9.5V4.75L9 7.25a7.5 7.5 0 016 0l3.75-2.5V9.5a7.5 7.5 0 011.5 4.5c0 4.14-3.36 6.75-8.25 6.75S3.75 18.14 3.75 14a7.5 7.5 0 011.5-4.5z" />
        <path strokeLinecap="round" d="M9.75 13.25h.01M14.25 13.25h.01" strokeWidth={2.25} />
      </svg>
    ),
  },
```

- [ ] **Step 2: Verify it renders in both nav bars**

Run: `npm run dev` and load `http://localhost:3000` — cat icon appears in the desktop sidebar (5th item) and mobile bottom bar; clicking it 404s (route arrives in Task 9). Then stop the dev server.

- [ ] **Step 3: Commit**

```bash
git add components/Sidebar.tsx
git commit -m "feat: add Kitties nav item"
```

---

### Task 9: Kitties route + dashboard components (life-milestones)

**Files:**
- Create: `app/kitties/page.tsx`
- Create: `components/kitties/KittiesDashboard.tsx`
- Create: `components/kitties/VisitFrequencyChart.tsx`
- Create: `components/kitties/WeightTrendChart.tsx`

**Interfaces:**
- Consumes: `getLitterSnapshots` (Task 7); `latestSnapshot`, `dailyCatSeries`, `CAT_COLORS`, `FALLBACK_CAT_COLOR`, `WEIGHT_BASELINES`, `LEVEL_STYLES`, types (Task 6); existing `AppShell`, `AuthGate`, `NamePicker`, auth actions; recharts
- Produces: the `/kitties` page

- [ ] **Step 1: Create the page (auth pattern copied from `app/house/page.tsx`)**

Create `app/kitties/page.tsx`:

```tsx
import { redirect } from 'next/navigation'
import { isAuthenticated, getUserName, getRole, getNewListingsCount, getLitterSnapshots } from '../actions'
import AuthGate from '@/components/AuthGate'
import NamePicker from '@/components/NamePicker'
import AppShell from '@/components/AppShell'
import KittiesDashboard from '@/components/kitties/KittiesDashboard'

export const dynamic = 'force-dynamic'

export default async function KittiesPage() {
  const authed = await isAuthenticated()
  if (!authed) return <AuthGate />
  const role = await getRole()
  if (role !== 'owner') redirect('/wedding')
  const userName = await getUserName()
  if (!userName) return <NamePicker />

  const [newListingsCount, rows] = await Promise.all([
    getNewListingsCount(),
    getLitterSnapshots(30),
  ])

  return (
    <AppShell userName={userName} newListingsCount={newListingsCount} role={role as 'owner' | 'wedding_helper'}>
      <KittiesDashboard rows={rows} />
    </AppShell>
  )
}
```

- [ ] **Step 2: Create the visit frequency chart**

Create `components/kitties/VisitFrequencyChart.tsx`:

```tsx
'use client'

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ReferenceLine, ResponsiveContainer } from 'recharts'
import { CAT_COLORS, FALLBACK_CAT_COLOR, type DailyPoint } from '@/lib/kitties'

interface Props {
  series: DailyPoint[]
  catNames: string[]
  /** 7-day average visits per cat, from the latest snapshot */
  averages: Record<string, number>
}

const tickStyle = { fontSize: 11, fill: '#78716c' }

export default function VisitFrequencyChart({ series, catNames, averages }: Props) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={series} barGap={2} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e7e5e4" vertical={false} />
        <XAxis dataKey="date" tick={tickStyle} tickLine={false} axisLine={{ stroke: '#d6d3d1' }} tickFormatter={(d: string) => d.slice(5)} />
        <YAxis allowDecimals={false} tick={tickStyle} tickLine={false} axisLine={false} width={28} />
        <Tooltip cursor={{ fill: '#f5f5f4' }} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {catNames.map((name) => (
          <Bar key={name} dataKey={name} fill={CAT_COLORS[name] ?? FALLBACK_CAT_COLOR} radius={[4, 4, 0, 0]} maxBarSize={12} />
        ))}
        {catNames.map((name) =>
          averages[name] != null ? (
            <ReferenceLine
              key={`avg-${name}`}
              y={averages[name]}
              stroke={CAT_COLORS[name] ?? FALLBACK_CAT_COLOR}
              strokeDasharray="4 4"
              strokeOpacity={0.5}
              ifOverflow="extendDomain"
            />
          ) : null
        )}
      </BarChart>
    </ResponsiveContainer>
  )
}
```

- [ ] **Step 3: Create the weight trend chart**

Create `components/kitties/WeightTrendChart.tsx`:

```tsx
'use client'

import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ReferenceLine, ResponsiveContainer } from 'recharts'
import { CAT_COLORS, FALLBACK_CAT_COLOR, WEIGHT_BASELINES, type DailyPoint } from '@/lib/kitties'

interface Props {
  series: DailyPoint[]
  catNames: string[]
}

const tickStyle = { fontSize: 11, fill: '#78716c' }

export default function WeightTrendChart({ series, catNames }: Props) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={series} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e7e5e4" vertical={false} />
        <XAxis dataKey="date" tick={tickStyle} tickLine={false} axisLine={{ stroke: '#d6d3d1' }} tickFormatter={(d: string) => d.slice(5)} />
        <YAxis domain={['dataMin - 0.5', 'dataMax + 0.5']} tick={tickStyle} tickLine={false} axisLine={false} width={36} tickFormatter={(v: number) => v.toFixed(1)} unit=" lb" />
        <Tooltip />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {catNames.map((name) =>
          WEIGHT_BASELINES[name] != null ? (
            <ReferenceLine
              key={`baseline-${name}`}
              y={WEIGHT_BASELINES[name]}
              stroke={CAT_COLORS[name] ?? FALLBACK_CAT_COLOR}
              strokeDasharray="2 4"
              strokeOpacity={0.4}
              ifOverflow="extendDomain"
              label={{ value: `${name} 6/15 baseline`, position: 'insideBottomRight', fontSize: 10, fill: '#a8a29e' }}
            />
          ) : null
        )}
        {catNames.map((name) => (
          <Line
            key={name}
            dataKey={name}
            stroke={CAT_COLORS[name] ?? FALLBACK_CAT_COLOR}
            strokeWidth={2}
            dot={false}
            activeDot={{ r: 4 }}
            connectNulls
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}
```

- [ ] **Step 4: Create the dashboard**

Create `components/kitties/KittiesDashboard.tsx`:

```tsx
'use client'

import { latestSnapshot, dailyCatSeries, LEVEL_STYLES, type LitterSnapshotRow, type CatStat } from '@/lib/kitties'
import VisitFrequencyChart from './VisitFrequencyChart'
import WeightTrendChart from './WeightTrendChart'

interface Props {
  rows: LitterSnapshotRow[]
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="bg-white border border-stone-200 rounded-xl p-4">
      <h2 className="text-sm font-semibold text-stone-700 mb-3">{title}</h2>
      {children}
    </section>
  )
}

function CatChip({ cat }: { cat: CatStat }) {
  return (
    <div className={`flex items-baseline gap-2 border rounded-lg px-3 py-2 ${LEVEL_STYLES[cat.alert_level]}`}>
      <span className="font-semibold">{cat.name}</span>
      <span className="text-xs font-medium uppercase tracking-wide">{cat.alert_level}</span>
      {cat.alert_reason && <span className="text-xs">{cat.alert_reason}</span>}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-stone-500">{label}</div>
      <div className="text-lg font-semibold text-stone-800 tabular-nums">{value}</div>
    </div>
  )
}

export default function KittiesDashboard({ rows }: Props) {
  const latest = latestSnapshot(rows)

  if (!latest) {
    return (
      <div className="p-6 max-w-5xl mx-auto">
        <h1 className="text-xl font-semibold text-stone-800 mb-2">Kitties</h1>
        <p className="text-stone-500">
          No snapshots yet. Data appears after the litter robot monitor&apos;s next run (every 3 hours).
        </p>
      </div>
    )
  }

  const robot = latest.robot ?? {}
  const cats = latest.cats ?? []
  const visits = dailyCatSeries(rows, 'visits_24h')
  const weights = dailyCatSeries(rows, 'weight_lbs')
  const averages = Object.fromEntries(cats.map((c) => [c.name, c.avg_visits_7d]))
  const lastClean = robot.last_clean_cycle
    ? new Date(robot.last_clean_cycle).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
    : '—'

  return (
    <div className="p-6 max-w-5xl mx-auto flex flex-col gap-4 pb-20 lg:pb-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-stone-800">Kitties</h1>
        <span className="text-xs text-stone-400">
          Updated {new Date(latest.created_at).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}
        </span>
      </div>

      <div className="flex flex-wrap gap-2">
        {cats.map((cat) => (
          <CatChip key={cat.name} cat={cat} />
        ))}
        <div className={`flex items-baseline gap-2 border rounded-lg px-3 py-2 ${robot.online ? 'bg-stone-50 text-stone-700 border-stone-200' : 'bg-red-50 text-red-700 border-red-200'}`}>
          <span className="font-semibold">{robot.name ?? 'Robot'}</span>
          <span className="text-xs font-medium uppercase tracking-wide">{robot.online ? 'Online' : 'Offline'}</span>
        </div>
      </div>

      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="Visits per day (dashed = 7-day average)">
          <VisitFrequencyChart series={visits.series} catNames={visits.catNames} averages={averages} />
        </Card>
        <Card title="Weight trend">
          <WeightTrendChart series={weights.series} catNames={weights.catNames} />
        </Card>
      </div>

      <Card title="Robot">
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <Stat label="Drawer full" value={robot.drawer_full_pct != null ? `${robot.drawer_full_pct}%` : '—'} />
          <Stat label="Litter level" value={robot.litter_level_pct != null ? `${robot.litter_level_pct}%` : '—'} />
          <Stat label="Total cycles" value={robot.cycle_count != null ? String(robot.cycle_count) : '—'} />
          <Stat label="Last clean" value={lastClean} />
        </div>
        <div className="mt-3 text-xs text-stone-500">Status: {robot.status ?? '—'}</div>
      </Card>
    </div>
  )
}
```

- [ ] **Step 5: Verify build and render**

Run: `npx tsc --noEmit && npm run test:lib`
Expected: no new type errors; all lib tests pass.

Run: `npm run dev`, open `http://localhost:3000/kitties`.
Expected (pre-migration): the "No snapshots yet" empty state renders inside the app shell without errors. Eyeball for layout issues on desktop and narrow viewport. Stop the dev server.

- [ ] **Step 6: Commit**

```bash
git add app/kitties/page.tsx components/kitties/
git commit -m "feat: add Kitties dashboard tab"
```

---

### Task 10: Deployment (manual, Bryan's environment)

No code — a checklist. These need Bryan's AWS/Supabase/Vercel credentials.

- [ ] **Step 1: Create SSM parameters** (values from the Supabase project settings — Settings → API; use the `service_role` key, NOT the anon key):

```bash
aws ssm put-parameter --name "/litter-robot/supabase-url" --value "https://YOUR-PROJECT.supabase.co" --type String
aws ssm put-parameter --name "/litter-robot/supabase-service-key" --value "YOUR-SERVICE-ROLE-KEY" --type SecureString
```

- [ ] **Step 2: Apply the migration** — paste `supabase/migration-kitties.sql` into the Supabase dashboard SQL editor and run it.

- [ ] **Step 3: Deploy the Lambda** — from litter-robot-api: `cdk deploy` (no stack changes, but bundles the new `src/snapshot.py`).

- [ ] **Step 4: Smoke test the writer** — `aws lambda invoke --function-name LitterRobotMonitorStack-MonitorFunction* /dev/stdout`, then confirm a row exists: Supabase dashboard → Table editor → `litter_snapshots` (1 row with `robot` and `cats` populated).

- [ ] **Step 5: Deploy life-milestones** — push to the deployed branch; Vercel auto-deploys. Load `/kitties` and confirm the status chips and robot panel render from the first snapshot (charts fill in over the coming days).

---

## Verification checklist (post-implementation)

- `python -m pytest tests/ -v` — all green (litter-robot-api)
- `npm run test:lib && npx tsc --noEmit` — all green (life-milestones)
- Email alerting behavior unchanged: no modified assertions in pre-existing tests
- `/kitties` renders the empty state with zero rows and the full dashboard with rows
- Snapshot POST failure path: covered by `test_snapshot_failure_does_not_block_email_or_result`
