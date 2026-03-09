# Per-Cat Usage Tracking for Urinary Blockage Detection

**Date:** 2026-03-09
**Status:** Approved

## Problem

Male cats are at risk of fatal urinary tract blockage (24-48 hour window). The current Lambda monitors robot-level activity but cannot detect when a single cat stops using the box — especially when two cats (Biggie, 13.3 lbs & Smalls, 13.7 lbs) share one Litter Robot 4.

## Approach

Leverage Whisker Pet Profiles via `pylitterbot` to get per-cat visit data. The SmartScale feature is enabled and successfully distinguishes between the two cats despite the 0.4 lb weight difference.

Use `account.connect(load_pets=True)` and `pet.fetch_weight_history()` to retrieve timestamped visit logs per cat. Evaluate tiered alert thresholds every 3 hours.

## Alert Tiers

| Tier | Condition | Subject Prefix |
|------|-----------|---------------|
| WARNING | No visits in 16+ hours | `Litter Robot Warning:` |
| URGENT | No visits in 20+ hours | `URGENT Litter Robot Alert:` |
| WARNING | Daily visits < 50% of 7-day avg (min avg >= 1.5) | `Litter Robot Warning:` |

Normal frequency: 2-3 visits/day per cat.

## Existing Alerts

Robot-level alerts remain unchanged:
- Offline status
- Waste drawer full
- Error statuses (cat sensor fault, bonnet removed, motor fault, etc.)
- No clean cycles in 24 hours (robot-level inactivity)

Both robot-level and per-cat alerts can fire in the same run.

## Code Changes

### `src/handler.py`
- Add `load_pets=True` to `account.connect()`
- After robot evaluation, iterate `account.pets` and call `evaluate_pet()`
- Pass pet alerts to email formatting alongside robot alerts

### `src/alerts.py`
- Add `PetAlertResult` dataclass: `pet_name`, `tier`, `reason`, `hours_since_last_visit`, `visits_24h`, `avg_daily_visits_7d`
- Add `evaluate_pet(pet)` async function:
  - Calls `pet.fetch_weight_history(limit=50)`
  - Computes hours since last visit, visits in last 24h, 7-day daily average
  - Returns `list[PetAlertResult]` (can return multiple alerts per cat)
- Constants: `PET_WARNING_HOURS = 16`, `PET_URGENT_HOURS = 20`, `FREQUENCY_DROP_THRESHOLD = 0.5`, `MIN_AVG_FOR_FREQUENCY_CHECK = 1.5`

### `src/email.py`
- Update `format_alert_email()` to accept optional `pet_alerts` parameter
- Subject line uses highest severity tier across all alerts
- Body includes per-cat sections with visit statistics

### `cdk/stack.py`
- Change EventBridge schedule from `Rate.hours(6)` to `Rate.hours(3)`

### Tests
- Update `test_alerts.py`, `test_handler.py`, `test_email.py` for new behavior

## Edge Cases

- **Sparse data (< 7 days):** Skip frequency drop check, still apply 16h/20h zero-visit checks
- **Inactive pet (`is_active == False`):** Skip entirely
- **Empty weight history:** Treat as no data, trigger warning only (not urgent — could be API issue)

## No New Infrastructure

No new files, dependencies, or AWS resources. Only changes to existing modules and the EventBridge schedule.
