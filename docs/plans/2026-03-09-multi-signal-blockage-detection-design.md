# Multi-Signal Blockage Detection Design

## Problem

The current per-cat usage tracking system alerts when a cat stops visiting the litter box (too few visits or frequency drops). However, a cat with a urinary blockage often presents the opposite behavior: **frequent visits to the box while straining to urinate but not producing anything**. The current system would interpret these frequent visits as healthy activity, masking a medical emergency.

## Threat Model

A blocked cat generates many weight events (straining), which satisfies the current visit-counting system. The system needs additional signals to distinguish productive visits from non-productive straining.

## Constraints

- Litter-Robot 4 with SmartScale
- 2 cats sharing one robot
- `WeightMeasurement` provides only `timestamp` + `weight` (no duration)
- `litter_level` and `cycle_count` are robot-wide, not per-cat
- Priority: reduce false negatives (never miss a real blockage)

## Design: Three-Layer Detection

The system uses a primary behavioral signal (visit frequency spikes) with two corroborating signals (litter level stability, weight stability) that upgrade alert severity when present.

### Layer 1: Frequency Spike Detection (Primary)

Extends `evaluate_pet()` to alert on abnormally **high** visit counts, complementing the existing low-visit alerts.

- **WARNING**: 24h visit count > 2x the 7-day daily average (requires 7-day avg >= 1.5)
- **URGENT**: 24h visit count > 3x the 7-day daily average

Thresholds are relative to each cat's own baseline, avoiding false alarms for naturally frequent visitors.

### Layer 2: Litter Level Corroboration

Checked only when a Layer 1 frequency spike is detected. Robot-wide signal.

- Compare `litter_level` change over the spike window
- If a cat's visits spiked but `litter_level` remained flat or rose, that suggests non-productive visits
- **Effect**: Upgrades a WARNING to URGENT when corroborated

**Limitation**: With 2 cats, the other cat's normal usage will cause litter level changes. This signal is only meaningful when the change is disproportionately small relative to total visits from both cats. Weak in isolation, useful as a tiebreaker.

### Layer 3: Weight Delta Corroboration

Checked only when a Layer 1 frequency spike is detected. Per-cat signal.

- Examine weight readings across the cat's visits in the spike window
- Calculate weight variance — unusually stable weight across many visits suggests no elimination is occurring (expected ~0.04-0.11 lbs loss per void)
- Compare to the cat's historical weight variance to establish individual baseline

**Effect**: Upgrades a WARNING to URGENT when corroborated.

**Caveat**: Depends on SmartScale precision. If readings are too coarse (e.g., rounded to 0.5 lbs), this signal should be disabled rather than producing noise.

### Combined Logic

```
Frequency spike detected (Layer 1)
├── Spike alone → WARNING ("Unusual visit frequency")
├── Spike + flat litter level (Layer 2) → URGENT
├── Spike + flat weight across visits (Layer 3) → URGENT
└── Spike + both corroborating → URGENT with high-confidence message
```

No visit spike → Layers 2 and 3 are not evaluated.

## Validation Needed

- **Layer 2**: Verify `litter_level` updates frequently enough between visits to be useful
- **Layer 3**: Examine real weight history data to assess SmartScale precision; disable if too coarse

## What Stays the Same

- Existing alerts (too few visits, frequency drops, robot errors) are untouched
- Same `PetAlertResult` dataclass structure (tier + reason fields)
- Same email formatting pipeline and Lambda handler flow
- Same 3-hour monitoring cadence

## Implementation Status

- **Layer 1 (Frequency Spike)**: Implemented — detects WARNING at 2x baseline, URGENT at 3x baseline
- **Layer 2 (Litter Level)**: Deferred — requires persistent storage (DynamoDB or similar) to track `litter_level` snapshots over time. Current API only provides a point-in-time value, so delta analysis is not possible without infrastructure changes.
- **Layer 3 (Weight Stability)**: Implemented — corroborates Layer 1 WARNING spikes by analyzing weight variance across visits. Upgrades to URGENT when weight is suspiciously stable (stdev < 0.03 lbs).
