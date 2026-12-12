# ADR-001: `event_time_kind` is declared per record, not per DAG node

Status: accepted (FIX-R1 implementation; formalised in FIX-R2 after GPT
final-review R2 finding P2-R2-03).

## Context

PROJECT_BOOK §9.2 defines the future-event violation as: "`event_time`
later than the decision cutoff, and the node declares it a historical
observation rather than a pre-announced schedule" （该节点声明为历史观测而非
预先公布的日程）. The wording places the observation/schedule declaration on
the DAG node.

The implementation declares the semantics per fact record instead:
`FactRecord.event_time_kind` ∈ {`OBSERVATION` (default),
`PREANNOUNCED_SCHEDULE`, `UNKNOWN`} in schema `asoffence.records/1`.

## Decision

Event-time semantics are declared **per record**, via
`FactRecord.event_time_kind`. There is no node-level declaration in
`asoffence.features/1`.

- `OBSERVATION` (default, the §4.1 meaning): `event_time` after the
  decision time is `FUTURE_EVENT` (LEAK).
- `PREANNOUNCED_SCHEDULE`: the record is judged by its announcement
  `available_at`; a schedule announced before the decision is clean even
  though the event itself is in the future.
- `UNKNOWN`: a future `event_time` yields the additive INDETERMINATE
  finding `EVENT_TIME_KIND_UNKNOWN`; it never suppresses an independently
  established temporal leak.

## Rationale

- One data source routinely mixes both kinds: an earnings feed carries
  historical observations and pre-announced future earnings dates through
  the same source node. A node-level declaration would force splitting
  such a source into two nodes (and two lineage streams) to express what
  is a per-record fact.
- The declaration is evidence about the record, supplied by whoever
  exported the record; the DAG declares dependency structure, not data
  semantics. Keeping semantics with the record keeps each contract in one
  place.
- Record-level declaration is strictly more expressive: a node-level
  declaration is the special case where every record through the node
  carries the same kind.

## Consequences

- `docs/DATA_SCHEMA.md` documents `event_time_kind` as a per-record field
  (default `OBSERVATION`); `PREANNOUNCED_SCHEDULE` requires `event_time`.
- The frozen spec text (§9.2, node-level wording) is superseded on this
  point by this ADR; the spec files themselves are unchanged. The
  semantics implemented and tested are the record-level ones above
  (regressions: `test_p1_02_*`, `test_review_p1_02_*`,
  `test_review2_p1_01_*` in `tests/unit/test_fix_r1.py`, mirrored in the
  independent oracle).
- Agent-returned records follow the same per-record semantics.
