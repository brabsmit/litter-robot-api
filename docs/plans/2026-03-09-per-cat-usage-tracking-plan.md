# Per-Cat Usage Tracking Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Detect per-cat litter box usage exceptions (zero visits, frequency drops) to provide early warning of urinary tract blockage in male cats sharing one Litter Robot 4.

**Architecture:** Extend the existing Lambda monitor to load Whisker Pet Profiles via `pylitterbot`, fetch per-cat weight history (visit logs), and evaluate tiered alert thresholds (16h warning, 20h urgent, 50% frequency drop). Alerts are emailed with severity-differentiated subjects.

**Tech Stack:** Python 3.12, pylitterbot (Pet API), boto3 (SES/SSM), AWS CDK, pytest

---

### Task 1: Add PetAlertResult dataclass and constants to alerts.py

**Files:**
- Modify: `src/alerts.py:1-15`
- Test: `tests/test_alerts.py`

**Step 1: Write the failing test**

Add to `tests/test_alerts.py`:

```python
from src.alerts import PetAlertResult, PET_WARNING_HOURS, PET_URGENT_HOURS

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
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_alerts.py::TestPetAlertResult -v`
Expected: FAIL with ImportError

**Step 3: Write minimal implementation**

Add to `src/alerts.py` after line 15 (after `INACTIVITY_THRESHOLD`):

```python
PET_WARNING_HOURS = 16
PET_URGENT_HOURS = 20
FREQUENCY_DROP_THRESHOLD = 0.5
MIN_AVG_FOR_FREQUENCY_CHECK = 1.5


@dataclass
class PetAlertResult:
    pet_name: str
    tier: str  # "WARNING" or "URGENT"
    reason: str
    hours_since_last_visit: float
    visits_24h: int
    avg_daily_visits_7d: float
```

**Step 4: Run test to verify it passes**

Run: `pytest tests/test_alerts.py::TestPetAlertResult -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "feat: add PetAlertResult dataclass and usage tracking constants"
```

---

### Task 2: Add evaluate_pet() function to alerts.py

**Files:**
- Modify: `src/alerts.py` (add async function after `_get_last_cycle_time`)
- Test: `tests/test_alerts.py`

**Step 1: Write the failing tests**

Add to `tests/test_alerts.py`:

```python
import asyncio
from src.alerts import evaluate_pet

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
        # Only 3 days of data, 1 visit per day — avg is 1.0 which is < MIN_AVG
        history = [
            _make_weight_measurement(now - timedelta(hours=2), 13.3),
            _make_weight_measurement(now - timedelta(days=1, hours=2), 13.3),
            _make_weight_measurement(now - timedelta(days=2, hours=2), 13.3),
        ]
        pet = _make_pet(name="Biggie", weight_history=history)
        result = asyncio.run(evaluate_pet(pet))
        # Should not trigger frequency alert (avg 1.0 < 1.5 threshold)
        assert not any("frequency" in a.reason.lower() for a in result)
```

**Step 2: Run tests to verify they fail**

Run: `pytest tests/test_alerts.py::TestEvaluatePet -v`
Expected: FAIL with ImportError for `evaluate_pet`

**Step 3: Write implementation**

Add to `src/alerts.py` after `_get_last_cycle_time()`:

```python
async def evaluate_pet(pet) -> list[PetAlertResult]:
    """Evaluate a pet's litter box usage and return alerts for anomalies."""
    if not pet.is_active:
        return []

    await pet.fetch_weight_history(limit=50)
    history = pet.weight_history

    if not history:
        return [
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

    return alerts
```

**Step 4: Run tests to verify they pass**

Run: `pytest tests/test_alerts.py::TestEvaluatePet -v`
Expected: All PASS

**Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "feat: add evaluate_pet() for per-cat usage tracking"
```

---

### Task 3: Update email formatting for pet alerts

**Files:**
- Modify: `src/email.py`
- Test: `tests/test_email.py`

**Step 1: Write the failing tests**

Add to `tests/test_email.py`:

```python
from src.alerts import PetAlertResult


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

    def test_no_alerts_at_all_not_called(self):
        # Edge case: no robot alerts, no pet alerts, no error
        subject, body = format_alert_email([])
        # Existing behavior: this would produce empty subject
        # We don't change this — handler won't call format if no alerts
```

**Step 2: Run tests to verify they fail**

Run: `pytest tests/test_email.py::TestPetAlertEmail -v`
Expected: FAIL — `format_alert_email` doesn't accept `pet_alerts` kwarg

**Step 3: Write implementation**

Replace `src/email.py` contents:

```python
from src.alerts import AlertResult, PetAlertResult


def format_alert_email(
    alerts: list[AlertResult],
    api_error: str | None = None,
    pet_alerts: list[PetAlertResult] | None = None,
) -> tuple[str, str]:
    """Format alert data into an email subject and plain-text body."""
    if api_error:
        subject = "Litter Robot Monitor: Unable to check status"
        body = (
            "The Litter Robot monitor was unable to check your robot's status.\n\n"
            f"Error: {api_error}\n\n"
            "Please verify your Whisker credentials and network connectivity."
        )
        return subject, body

    pet_alerts = pet_alerts or []
    sections = []

    # Robot alert sections
    for alert in alerts:
        last_cycle = (
            alert.last_cycle_time.strftime("%Y-%m-%d %H:%M UTC")
            if alert.last_cycle_time
            else "Unknown"
        )
        sections.append(
            f"Robot: {alert.robot_name}\n"
            f"Status: {alert.status}\n"
            f"Problem: {alert.reason}\n"
            f"Last cycle: {last_cycle}"
        )

    # Pet alert sections
    for pet_alert in pet_alerts:
        sections.append(
            f"Cat: {pet_alert.pet_name}\n"
            f"Tier: {pet_alert.tier}\n"
            f"Problem: {pet_alert.reason}\n"
            f"Hours since last visit: {pet_alert.hours_since_last_visit}\n"
            f"Visits (24h): {pet_alert.visits_24h}\n"
            f"Avg daily visits (7d): {pet_alert.avg_daily_visits_7d}"
        )

    # Determine subject based on highest severity
    has_urgent = any(pa.tier == "URGENT" for pa in pet_alerts)

    if has_urgent:
        pet_names = ", ".join(
            pa.pet_name for pa in pet_alerts if pa.tier == "URGENT"
        )
        subject = f"URGENT Litter Robot Alert: {pet_names}"
    elif pet_alerts and not alerts:
        pet_names = ", ".join(pa.pet_name for pa in pet_alerts)
        subject = f"Litter Robot Warning: {pet_names}"
    elif pet_alerts and alerts:
        robot_names = ", ".join(a.robot_name for a in alerts)
        pet_names = ", ".join(pa.pet_name for pa in pet_alerts)
        subject = f"Litter Robot Warning: {robot_names}, {pet_names}"
    else:
        robot_names = ", ".join(a.robot_name for a in alerts)
        subject = f"Litter Robot Alert: {robot_names}"

    body = "\n\n---\n\n".join(sections)
    return subject, body
```

**Step 4: Run all email tests**

Run: `pytest tests/test_email.py -v`
Expected: All PASS (both old and new tests)

**Step 5: Commit**

```bash
git add src/email.py tests/test_email.py
git commit -m "feat: add pet alert formatting with tiered email subjects"
```

---

### Task 4: Update handler to load pets and evaluate usage

**Files:**
- Modify: `src/handler.py`
- Test: `tests/test_handler.py`

**Step 1: Write the failing tests**

Add to `tests/test_handler.py`:

```python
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
```

**Step 2: Run tests to verify they fail**

Run: `pytest tests/test_handler.py::TestHandlerPetAlerts -v`
Expected: FAIL — handler doesn't process pets

**Step 3: Write implementation**

Update `src/handler.py`:

Change import (line 7):
```python
from src.alerts import evaluate_robot, evaluate_pet
```

Update `_check_robots()` to also return pet alerts. Rename to `_check_robots_and_pets()`:

```python
async def _check_robots_and_pets() -> tuple[list, list, str | None]:
    """Connect to Whisker API and evaluate all robots and pets.
    Returns (robot_alerts, pet_alerts, error).
    """
    username = _get_param("/litter-robot/whisker-username", decrypt=True)
    password = _get_param("/litter-robot/whisker-password", decrypt=True)

    account = Account()
    try:
        await account.connect(
            username=username, password=password, load_robots=True, load_pets=True
        )

        robot_alerts = []
        for robot in account.robots:
            activities = await robot.get_activity_history(limit=100)
            result = evaluate_robot(robot, activities)
            if result is not None:
                robot_alerts.append(result)

        pet_alerts = []
        for pet in account.pets:
            results = await evaluate_pet(pet)
            pet_alerts.extend(results)

        return robot_alerts, pet_alerts, None
    finally:
        await account.disconnect()
```

Update `handler()` function:

```python
def handler(event, context):
    """Lambda entry point."""
    last_error = None
    for attempt in range(2):
        try:
            robot_alerts, pet_alerts, error = asyncio.run(_check_robots_and_pets())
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
        return {"statusCode": 200, "body": f"Alerts sent for {len(robot_alerts)} robot(s), {len(pet_alerts)} pet(s)"}

    logger.info("All robots and pets healthy, no alerts.")
    return {"statusCode": 200, "body": "No alerts, all robots and pets healthy"}
```

**Step 4: Update mock_account fixture**

In `tests/test_handler.py`, update the `mock_account` fixture to include empty pets by default:

```python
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
```

**Step 5: Run all handler tests**

Run: `pytest tests/test_handler.py -v`
Expected: All PASS (old and new)

**Step 6: Commit**

```bash
git add src/handler.py tests/test_handler.py
git commit -m "feat: integrate per-cat usage evaluation into Lambda handler"
```

---

### Task 5: Update EventBridge schedule to 3 hours

**Files:**
- Modify: `cdk/stack.py:81`

**Step 1: Change the schedule**

In `cdk/stack.py` line 81, change:
```python
schedule=events.Schedule.rate(Duration.hours(6)),
```
to:
```python
schedule=events.Schedule.rate(Duration.hours(3)),
```

**Step 2: Verify CDK synth works**

Run: `cd /Users/bryan/Documents/GitHub/litter-robot-api && cdk synth --quiet 2>&1 | tail -5`
Expected: No errors (or confirm the template generates)

**Step 3: Commit**

```bash
git add cdk/stack.py
git commit -m "feat: increase monitoring frequency to every 3 hours"
```

---

### Task 6: Run full test suite and verify

**Step 1: Run all tests**

Run: `pytest tests/ -v`
Expected: All tests pass

**Step 2: Verify no import issues**

Run: `python -c "from src.alerts import evaluate_robot, evaluate_pet, AlertResult, PetAlertResult; print('OK')"`
Expected: `OK`

**Step 3: Final commit if any cleanup needed**

Only commit if there are changes from fixing test issues.
