# Data Schema (AsOfFence 1.0.0)

Frozen input/output contracts. Source of truth: `PROJECT_BOOK.md` §10 (SPEC 1.0.0).
All timestamps are ISO-8601 with an explicit timezone, normalised to UTC.
Naive (timezone-less) timestamps are rejected — the loader never guesses the OS timezone.

## Facts — `asoffence.records/1`

CSV / JSONL / Parquet, one row per record.

| Field | Type | Required | Notes |
|---|---|---|---|
| `record_id` | string | yes | globally unique |
| `asset_id` | string | yes | ticker / asset identifier |
| `field` | string | yes | e.g. `eps`, `close`, `revenue` |
| `value` | scalar | yes | number or text |
| `event_time` | ISO-8601 UTC | for `PREANNOUNCED_SCHEDULE` | time of observation or scheduled event |
| `event_time_kind` | enum | no (default `OBSERVATION`) | Declared per record (see `docs/adr/ADR-001-event-time-kind-record-level.md`). A future `OBSERVATION` is `FUTURE_EVENT`. A `PREANNOUNCED_SCHEDULE` is checked by its announcement availability. A future event of `UNKNOWN` kind is `EVENT_TIME_KIND_UNKNOWN`. |
| `period_start` / `period_end` | date | no | economic period described |
| `available_at` | ISO-8601 UTC | EXACT/PROXY: yes; UNKNOWN: must be absent | earliest time the data could reasonably be used |
| `ingested_at` | ISO-8601 UTC | OBSERVED mode: yes | when the record entered the research pipeline |
| `availability_basis` | enum | yes | `EXACT` / `PROXY` / `UNKNOWN` |
| `source_id` | string | yes | data source identifier |
| `revision_id` | string | yes | version of this record |
| `supersedes_id` | string/null | no | record this version replaces |
| `unit` / `currency` | string | no | |

Rules: `period_end` is never a substitute for `available_at`. `PROXY` timestamps
(e.g. EDGAR acceptance time) are usable but every report carries a warning.
`UNKNOWN` facts can never contribute to a `CLEAN` verdict.

## Decisions — `asoffence.decisions/1`

| Field | Type | Required | Notes |
|---|---|---|---|
| `decision_id` | string | yes | globally unique |
| `asset_id` | string | yes | decision asset |
| `decision_time` | ISO-8601 UTC | yes | information cutoff |
| `visibility_mode` | enum | no (default `PUBLIC`) | `PUBLIC` / `OBSERVED` |
| `cutoff_policy` | enum | no (default `strict_before`) | `strict_before` / `inclusive` |
| `universe_id` | string | no | declared cross-asset universe |

`PUBLIC` eligibility: `available_at < decision_time` (strict) or `<=` (inclusive, only
with explicit evidence of ordering). `OBSERVED` eligibility uses
`max(available_at, ingested_at)`; a missing `ingested_at` in OBSERVED mode is
`INDETERMINATE`.

## Feature manifest — `asoffence.features/1`

JSON: `{"schema": "asoffence.features/1", "nodes": [...]}`. Each node:

| Field | Type | Required | Notes |
|---|---|---|---|
| `feature_id` | string | yes | unique node id |
| `kind` | enum | no (default `feature`) | `feature` / `source` |
| `op` | enum | feature nodes: yes | `latest`, `lag`, `rolling_mean`, `rolling_sum`, `ratio`, `cross_sectional_rank`, `group_mean` |
| `parents` | list[string] | no | upstream node ids; source nodes must have none |
| `scope` | enum | no (default `same_asset`) | `same_asset` / `cross_asset` |
| `window` | int ≥ 1 | no | rolling/lag window |
| `universe_id` | string | cross_asset: yes | declared cross-section set |

Cycles and dangling parents are rejected. The lineage consumer must match the
decision asset in both scopes. A `same_asset` source must also match the decision asset.

## Universe members

Pass `--universes` to `validate` or `audit` with a local JSON object such as
`{"U1": ["AAPL", "MSFT"]}`. The loader exposes this mapping as `Bundle.universe_members`.
A `cross_asset` source must belong to its feature's declared universe. A source
outside a supplied member list produces `CROSS_ENTITY`. An omitted member
list produces `UNIVERSE_MEMBERSHIP_UNVERIFIED`.

## Lineage — `asoffence.lineage/1`

CSV / JSONL: `decision_id,feature_id,source_record_id,consumer_asset_id,dependency_role`
plus the optional `source_node_id` column (FIX-R2, additive). CSV values are
read verbatim — identifiers are never whitespace-trimmed, so `" EA"` and
`"EA"` stay distinct records across formats; a whitespace-only cell counts as
empty, and padded enum/timestamp values fail validation instead of being
silently reinterpreted. Ambiguous input is rejected, never reinterpreted:
duplicate CSV headers (exact or after whitespace normalization), duplicate
JSON object keys, malformed CSV quoting (unterminated quoted fields), and
CSV rows whose field count differs from the header are loader errors.
Timestamps use one explicit ISO-8601 profile — extended calendar date,
`T`/`t`/space separator, optional seconds and fraction, mandatory offset
designator (`Z`/`z` or ASCII `±HH:MM`) — with at most microsecond
precision: sub-microsecond fractions (and nanosecond Parquet columns,
nanosecond-carrying Python timestamps, epoch numbers, numeric strings,
basic-format and naive timestamps) are rejected instead of truncated,
because truncation could move an availability time across a cutoff. Every
timestamp is normalized to UTC at load (stored as a plain `datetime`), so
comparisons are true instant comparisons even across DST transitions and
serialization cannot change a verdict. Period dates are ISO calendar
dates (`YYYY-MM-DD`) with `period_start ≤ period_end`. A fact's `value`
is a required finite scalar (NaN and infinity are rejected; CSV scalars
are coerced — `00012` reads as the integer 12).
Every row must reference an existing decision, feature and record. Lineage is the
actual usage evidence; without it the audit can only report `REPLAY_ONLY`.

**Source binding.** A source node's field is the last dotted segment of its
id, so several source nodes can provide the same field (`vendor_a.eps`,
`vendor_b.eps`). Each row is bound to one concrete source node:

- `source_node_id` supplied: it must name a source node reachable from the
  row's feature that provides the record's field. An unknown node, a
  feature node, an unreachable node, or a field mismatch yields
  `LINEAGE_SOURCE_UNRESOLVED` (INDETERMINATE) and the row covers no branch.
  A supplied binding is judged before the empty-candidate case: an invalid
  explicit binding is `LINEAGE_SOURCE_UNRESOLVED` even when the field has
  no reachable source on the feature.
- `source_node_id` omitted: the binding is inferred only when exactly one
  reachable source node provides the record's field. With two or more
  candidates the row is `LINEAGE_SOURCE_UNRESOLVED`; with none it is
  `LINEAGE_FIELD_UNRESOLVED`.
- One record bound to two different source nodes within the same decision
  is contradictory lineage: every row for that record becomes
  `LINEAGE_SOURCE_UNRESOLVED` and covers no branch.
- Lineage endpoints must be feature nodes (`kind: "feature"`). A row
  naming a source node is rejected at validation and reported as
  `MISSING_LINEAGE` if audited directly.

Branch coverage is per source node: a covered feature needs a bound row for
every source node reachable through its parents, and the witness path goes
through the bound node. Asset-isolation findings (consumer mismatch,
same-asset source mismatch, universe membership) are deterministic and are
reported even when a record's availability is `UNKNOWN`; only the temporal
checks require a determinable effective time.

## Agent access list — `asoffence.agent-access/1`

JSONL, one tool call per row: `decision_id, agent_id, tool_name, source_id,
requested_at, returned_at, requested_window_start, requested_window_end, record_ids`.
`requested_at` must be ≤ `returned_at` (impossible chronology is rejected).
Every supplied window endpoint is judged against the decision time: a
window starting after the decision, a window ending after it, or an
unbounded window (start without end) is `AGENT_WINDOW_MISMATCH`; an
end-only window ending at or before the decision is confined. A call
without `record_ids` can only be audited on window/time and is flagged
`LINEAGE_INCOMPLETE` — it never proves which records were returned.

## Report — `asoffence.report/1`

JSON/Markdown. Contains `run_id`, input SHA-256 hashes, program version, mode,
cutoff policy, summary counts, per-decision and per-feature results, violation
classes, shortest witness paths, unknown reasons, and the limitations statement.
Statuses: `LEAK` (≥1 confirmed violation), `CLEAN` (all audited actual deps
verified), `INDETERMINATE` (key evidence missing), `REPLAY_ONLY` (declarative
replay only, no actual lineage — never equivalent to `CLEAN`).

Violation classes: `AVAILABILITY_AFTER_CUTOFF`, `FUTURE_EVENT`, `CROSS_ENTITY`,
`LATE_REVISION`, `MISSING_LINEAGE`, `UNKNOWN_AVAILABILITY`, `AGENT_WINDOW_MISMATCH`,
`UNIVERSE_MISMATCH` (different feature and decision universe IDs),
`UNIVERSE_MEMBERSHIP_UNVERIFIED` (no member list for the feature universe),
`EVENT_TIME_KIND_UNKNOWN` (future event with undeclared semantics),
`LINEAGE_FIELD_UNRESOLVED` (no reachable DAG source for the lineage field), and
`LINEAGE_SOURCE_UNRESOLVED` (the row identifies no unique source node, its
explicit binding is invalid, or its record is bound to multiple source nodes
within the decision).
The last five classes are INDETERMINATE findings.
