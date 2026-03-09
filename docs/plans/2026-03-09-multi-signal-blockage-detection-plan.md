# Multi-Signal Blockage Detection Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Detect urinary blockage in cats that visit the litter box frequently (straining) but don't actually urinate, using a three-layer signal system.

**Architecture:** Layer 1 (frequency spike) extends the existing `evaluate_pet()` function with new thresholds. Layer 3 (weight stability) adds a helper function and corroborates Layer 1 spikes. Layer 2 (litter level tracking) is deferred — it requires persistent storage to track `litter_level` over time, which is a separate infrastructure task.

**Tech Stack:** Python 3.12, pytest, pylitterbot, AWS Lambda

---

### Task 1: Frequency Spike WARNING Detection

**Files:**
- Modify: `src/alerts.py:17-20` (add constants)
- Modify: `tests/test_alerts.py:7` (update imports)
- Modify: `tests/test_alerts.py` (add test to TestEvaluatePet class)

**Step 1: Add constants and write the failing test**

Add constants to `src/alerts.py` after line 20:

```python
FREQUENCY_SPIKE_WARNING_MULTIPLIER = 2.0
FREQUENCY_SPIKE_URGENT_MULTIPLIER = 3.0
```

Add to the import in `tests/test_alerts.py` line 7:

```python
from src.alerts import (
    evaluate_robot, evaluate_pet, AlertResult, PetAlertResult,
    PET_WARNING_HOURS, PET_URGENT_HOURS,
    FREQUENCY_SPIKE_WARNING_MULTIPLIER, FREQUENCY_SPIKE_URGENT_MULTIPLIER,
)
```

Add test to the `TestEvaluatePet` class in `tests/test_alerts.py`:

```python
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
    for hour in range(1, 6):
        history.append(
            _make_weight_measurement(now - timedelta(hours=hour), 13.3)
        )
    pet = _make_pet(name="Biggie", weight_history=history)
    result = asyncio.run(evaluate_pet(pet))
    assert any(
        a.tier == "WARNING" and "spike" in a.reason.lower() for a in result
    )
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_alerts.py::TestEvaluatePet::test_frequency_spike_warning -v`
Expected: FAIL (no spike detection logic exists yet)

**Step 3: Implement frequency spike WARNING in evaluate_pet()**

Add to `src/alerts.py` in `evaluate_pet()`, after the frequency drop check (after line 162, before `return alerts`):

```python
    # Frequency spike alert (possible straining/blockage)
    if avg_daily_7d >= MIN_AVG_FOR_FREQUENCY_CHECK:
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
            alerts.append(
                PetAlertResult(
                    pet_name=pet.name,
                    tier="WARNING",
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
```

**Step 4: Run test to verify it passes**

Run: `pytest tests/test_alerts.py::TestEvaluatePet::test_frequency_spike_warning -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "feat: add frequency spike WARNING detection for possible blockage"
```

---

### Task 2: Frequency Spike URGENT Detection

**Files:**
- Modify: `tests/test_alerts.py` (add test to TestEvaluatePet class)

**Step 1: Write the failing test**

Add test to `TestEvaluatePet` in `tests/test_alerts.py`:

```python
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
    # 7 visits in last 24h (3.5x the 2/day baseline = above 3x threshold)
    for hour in range(1, 8):
        history.append(
            _make_weight_measurement(now - timedelta(hours=hour), 13.3)
        )
    pet = _make_pet(name="Biggie", weight_history=history)
    result = asyncio.run(evaluate_pet(pet))
    assert any(
        a.tier == "URGENT" and "spike" in a.reason.lower() for a in result
    )
```

**Step 2: Run test to verify it passes**

Run: `pytest tests/test_alerts.py::TestEvaluatePet::test_frequency_spike_urgent -v`
Expected: PASS (implementation was added in Task 1)

**Step 3: Add edge case test — spike not triggered when below threshold**

```python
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
```

**Step 4: Run full test suite**

Run: `pytest tests/test_alerts.py -v`
Expected: All PASS

**Step 5: Commit**

```bash
git add tests/test_alerts.py
git commit -m "test: add frequency spike URGENT and edge case tests"
```

---

### Task 3: Weight Stability Helper Function

**Files:**
- Modify: `src/alerts.py` (add helper function)
- Modify: `tests/test_alerts.py` (add test class)

**Step 1: Write the failing tests**

Add a new test class to `tests/test_alerts.py`. Import the new function:

Update import at top of `tests/test_alerts.py`:

```python
from src.alerts import (
    evaluate_robot, evaluate_pet, AlertResult, PetAlertResult,
    PET_WARNING_HOURS, PET_URGENT_HOURS,
    FREQUENCY_SPIKE_WARNING_MULTIPLIER, FREQUENCY_SPIKE_URGENT_MULTIPLIER,
    is_weight_suspiciously_stable,
)
```

Add new test class:

```python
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
```

**Step 2: Run tests to verify they fail**

Run: `pytest tests/test_alerts.py::TestWeightStability -v`
Expected: FAIL (function doesn't exist)

**Step 3: Implement the helper function**

Add to `src/alerts.py` before `evaluate_pet()` (after `_get_last_cycle_time`):

```python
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
```

**Step 4: Run tests to verify they pass**

Run: `pytest tests/test_alerts.py::TestWeightStability -v`
Expected: All PASS

**Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "feat: add weight stability analysis helper function"
```

---

### Task 4: Integrate Weight Stability as Corroboration

**Files:**
- Modify: `src/alerts.py` (update spike logic in evaluate_pet)
- Modify: `tests/test_alerts.py` (add corroboration tests)

**Step 1: Write the failing test**

Add to `TestEvaluatePet` in `tests/test_alerts.py`:

```python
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
```

**Step 2: Run tests to verify they fail**

Run: `pytest tests/test_alerts.py::TestEvaluatePet::test_frequency_spike_upgraded_by_stable_weight -v`
Expected: FAIL (tier is WARNING, not URGENT)

**Step 3: Update spike logic in evaluate_pet() to include corroboration**

Replace the frequency spike block added in Task 1 with:

```python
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
```

**Step 4: Run tests to verify they pass**

Run: `pytest tests/test_alerts.py -v`
Expected: All PASS

**Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "feat: integrate weight stability corroboration into spike detection"
```

---

### Task 5: Email Formatting for Spike Alerts

**Files:**
- Modify: `tests/test_email.py` (add test)

**Step 1: Write the test**

The existing email formatting code already handles any `PetAlertResult` — the `reason` field is rendered directly. Verify this works with spike reasons by adding a test to `TestPetAlertEmail` in `tests/test_email.py`:

```python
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
```

**Step 2: Run test to verify it passes**

Run: `pytest tests/test_email.py::TestPetAlertEmail::test_spike_alert_body_contains_details -v`
Expected: PASS (email formatting is generic and already handles this)

**Step 3: Commit**

```bash
git add tests/test_email.py
git commit -m "test: verify email formatting handles spike alert reasons"
```

---

### Task 6: Handler Integration Test for Spike Scenario

**Files:**
- Modify: `tests/test_handler.py` (add test to TestHandlerPetAlerts class)

**Step 1: Write the test**

Add to `TestHandlerPetAlerts` in `tests/test_handler.py`:

```python
def test_pet_frequency_spike_sends_email(self, mock_ssm, mock_ses, mock_account):
    account, robot = mock_account
    now = datetime.now(timezone.utc)

    pet = MagicMock()
    pet.name = "Biggie"
    pet.is_active = True

    # Build history: 2/day baseline for 6 days + 7 visits today (3.5x spike)
    history = []
    for day in range(1, 7):
        for hour_offset in [8, 20]:
            history.append(MagicMock(
                timestamp=now - timedelta(days=day, hours=hour_offset),
                weight=13.3,
            ))
    for hour in range(1, 8):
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
```

**Step 2: Run test to verify it passes**

Run: `pytest tests/test_handler.py::TestHandlerPetAlerts::test_pet_frequency_spike_sends_email -v`
Expected: PASS

**Step 3: Run full test suite**

Run: `pytest -v`
Expected: All PASS

**Step 4: Commit**

```bash
git add tests/test_handler.py
git commit -m "test: add handler integration test for frequency spike alert"
```

---

### Task 7: Final Verification and Layer 2 Documentation

**Files:**
- Modify: `docs/plans/2026-03-09-multi-signal-blockage-detection-design.md` (add Layer 2 deferral note)

**Step 1: Run full test suite**

Run: `pytest -v`
Expected: All PASS

**Step 2: Add Layer 2 deferral note to design doc**

Add to the end of `docs/plans/2026-03-09-multi-signal-blockage-detection-design.md`:

```markdown

## Implementation Status

- **Layer 1 (Frequency Spike)**: Implemented — detects WARNING at 2x baseline, URGENT at 3x baseline
- **Layer 2 (Litter Level)**: Deferred — requires persistent storage (DynamoDB or similar) to track `litter_level` snapshots over time. Current API only provides a point-in-time value, so delta analysis is not possible without infrastructure changes.
- **Layer 3 (Weight Stability)**: Implemented — corroborates Layer 1 WARNING spikes by analyzing weight variance across visits. Upgrades to URGENT when weight is suspiciously stable (stdev < 0.03 lbs).
```

**Step 3: Commit**

```bash
git add docs/plans/2026-03-09-multi-signal-blockage-detection-design.md
git commit -m "docs: update design doc with implementation status and Layer 2 deferral"
```
