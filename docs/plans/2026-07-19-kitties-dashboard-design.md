# Kitties Dashboard — Design

**Date:** 2026-07-19
**Status:** Approved
**Scope:** Spans two repos — `litter-robot-api` (data writer) and `life-milestones` (dashboard tab)

## Goal

A web dashboard giving Bryan at-a-glance insight into Smalls' and Biggie's litter box usage, complementing the existing email alert system (which remains the urgent-event channel). Lives as a new owner-only "Kitties" tab in the life-milestones Next.js app.

## Architecture

```
Whisker API ──> AWS Lambda (existing, every 3h)
                   ├── email alerts via SES (unchanged)
                   └── POST snapshot ──> Supabase (litter_snapshots)
                                             │
                       life-milestones /kitties tab reads last 30 days
```

One writer (the Lambda), one table, one reader (the Next.js tab). No Whisker auth logic outside the existing Python codebase.

## Component 1: Snapshot writer (litter-robot-api)

New module `src/snapshot.py`:

Prerequisite refactor in `src/alerts.py`: `evaluate_pet()` currently computes `visits_24h` / `avg_daily_visits_7d` internally but only surfaces them inside `PetAlertResult`s — an OK cat produces nothing. Extract that computation into a `PetStats` helper (weight history fetched once, stats returned for every cat, alerts derived from stats), so the snapshot carries stats for all cats without a second Whisker fetch. Existing alert behavior and tests unchanged.

New module `src/snapshot.py`:

- `build_snapshot(robots, pet_stats, pet_alerts) -> dict` — pure function assembling the payload:
  - `robot`: `{name, online, drawer_full_pct, litter_level_pct, cycle_count, last_clean_cycle (ISO), status}`
  - `cats`: list of `{name, weight_lbs, visits_24h, avg_visits_7d, alert_level ("OK"|"WARNING"|"URGENT"), alert_reason (str|null)}`
  - Cats with no alert get `alert_level: "OK"`. Fields unavailable from the API are `null`, never omitted.
- `post_snapshot(snapshot) -> bool` — POST to `{SUPABASE_URL}/rest/v1/litter_snapshots` with the service-role key (`apikey` + `Authorization: Bearer` headers). Uses stdlib `urllib` (no new runtime dependency).

Handler integration: after evaluation (whether or not alerts fired), build and post the snapshot. **Any snapshot failure is logged and swallowed** — it must never block or delay the email alert path. Config via two new SSM parameters: `/litter-robot/supabase-url` (String) and `/litter-robot/supabase-service-key` (SecureString); CDK stack grants read on both.

## Component 2: Storage (Supabase, migration in life-milestones)

`supabase/migration-kitties.sql`, applied manually via the Supabase dashboard SQL editor (project convention):

```sql
CREATE TABLE litter_snapshots (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at TIMESTAMPTZ DEFAULT NOW(),
  robot JSONB NOT NULL,
  cats JSONB NOT NULL
);
-- allow-all RLS, same pattern as existing tables
```

JSONB payloads let the Lambda evolve fields without further migrations. Volume is ~8 rows/day; the tab reads the last 30 days (~240 rows) and aggregates client-side. No retention policy needed at this scale.

## Component 3: Dashboard tab (life-milestones)

- **Nav:** "Kitties" item (cat icon) added to `components/Sidebar.tsx`, owner-only, appearing in both desktop sidebar and mobile bottom tab bar.
- **Route:** `app/kitties/page.tsx` — server component following the `/house` pattern: auth gate, owner-role redirect, fetches last 30 days of `litter_snapshots`, renders `components/kitties/KittiesDashboard.tsx`.
- **Aggregation:** `lib/kitties.ts` — pure functions turning raw snapshot rows into chart series: daily visit counts per cat (latest snapshot per day carries `visits_24h`; dedupe to one point per day per cat), weight series per cat, latest robot status.

Panels (recharts, already a dependency):

1. **Status header** — per-cat chip (OK/WARNING/URGENT + reason) and robot online/drawer summary. Shows "no data yet" state cleanly when the table is empty.
2. **Visit frequency** — visits/day per cat with 7-day-average reference line.
3. **Weight trend** — per-cat weight over time; reference annotations for the 2026-06-15 baselines (Smalls 13.6 lb, Biggie 12.8 lb).
4. **Robot panel** — drawer fill, litter level, cycles/day, last clean cycle.

## Error handling

- Lambda: snapshot build/POST failures logged, never raised past the handler's alert flow.
- Dashboard: missing/null fields render as "—"; an empty table renders an explicit empty state, not a crash; a Supabase read failure surfaces the app's standard error UI.

## Testing

- **Python (`tests/test_snapshot.py` + existing suites):** `build_snapshot` field mapping including null-handling and alert-level mapping; the `PetStats` refactor keeps all existing `evaluate_pet` tests green; handler test verifying a raising `post_snapshot` doesn't affect the email path.
- **TypeScript (`lib/kitties.test.ts`):** aggregation functions — daily dedupe, series construction, empty input — via the existing `test:lib` node-test pattern.

## Out of scope

- Historical backfill from Whisker (charts fill in as snapshots accumulate; revisit if week-one sparseness bothers Bryan).
- Any change to alert logic or email formatting.
- Multi-robot support in the UI (data shape supports it; UI assumes one robot).
