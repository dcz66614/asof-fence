# Limitations (AsOfFence 1.0.0)

Read this before trusting a verdict. Every report carries this statement in
short form; this document is the full version.

## What a verdict means

- **CLEAN** means: every audited actual dependency was verified against its
  `available_at` / `ingested_at` at the decision time. It is a statement
  about the lineage that was supplied, not about the strategy as a whole.
- **REPLAY_ONLY** means: no actual lineage was supplied, so only the
  declarative manifest was replayed. It proves nothing about the real
  strategy and is never equivalent to CLEAN.
- **INDETERMINATE** means key evidence is missing. Examples include unknown
  availability, missing `ingested_at` in OBSERVED mode, a future timestamp
  with `EVENT_TIME_KIND_UNKNOWN`, missing lineage for a feature or branch,
  an unresolved lineage field or source binding, a universe mismatch,
  unverified universe membership, or an agent call with no record IDs or
  unknown availability.
- **LEAK** means: at least one confirmed violation with a BFS witness path.

## What this tool cannot detect

1. **Hidden dependencies.** Only the declared feature DAG and the supplied
   actual lineage are audited. A dependency that exists in code but is not
   declared in the manifest or the lineage is invisible to the tool.
2. **Undeclared code paths.** The tool never executes user Python and never
   reads strategy code. A backtest that fetches data outside the declared
   pipeline is out of scope.
3. **Model-internal pre-training memory.** The tool audits accessible data
   inputs and feature dependencies only. It cannot detect contamination from
   a model's pre-training data, and it does not claim to.
4. **Wrong timestamps.** The audit trusts the `available_at` / `ingested_at`
   values it is given. If a data vendor's timestamps are wrong, the verdict
   is wrong in the same direction. PROXY timestamps are flagged in every
   report, never silently trusted.
5. **Semantic equivalence.** Two records with different ids but identical
   content are treated as different records. The tool does not deduplicate
   by value.
6. **Universe declarations.** A `cross_asset` feature must name a universe.
   If the decision also names a different universe, the audit reports
   `UNIVERSE_MISMATCH` (INDETERMINATE). Otherwise it checks the source asset
   against the feature universe's declared member list. A nonmember produces
   `CROSS_ENTITY` (LEAK). A missing list produces
   `UNIVERSE_MEMBERSHIP_UNVERIFIED` (INDETERMINATE). Historical membership
   reconstruction and survivorship bias are outside the audit's scope.
7. **Lineage fields with no DAG source.** A lineage row asserts that a
   feature consumed a record for a given field. If no source node for that
   field is reachable from the feature in the manifest DAG, the audit fails
   closed with `LINEAGE_FIELD_UNRESOLVED` (INDETERMINATE) instead of
   presenting the lineage edge as if it were a DAG path.
8. **Ambiguous source bindings.** A source node's field is the last dotted
   segment of its id, so two nodes can provide the same field (e.g.
   `vendor_a.eps` and `vendor_b.eps`). Each lineage row is bound to one
   concrete source node: its `source_node_id` when supplied, otherwise the
   unique reachable source providing the record's field. A row that cannot
   be bound — several reachable sources provide the field and no
   `source_node_id` is given, or the named node is unknown, not a source,
   unreachable, or provides a different field — fails closed with
   `LINEAGE_SOURCE_UNRESOLVED` (INDETERMINATE) and covers no branch. The
   audit never guesses which vendor a record came through. A record bound
   to two different source nodes within one decision is contradictory and
   proves neither branch. The binding asserts which feed a record arrived
   through; the audit does not cross-check the record's `source_id` against
   node identity (the schema defines no such mapping), so a consistently
   wrong binding is exporter error it cannot detect — the same trust
   boundary as exported timestamps (item 4). Asset-isolation
   violations (wrong consumer, wrong-asset source, non-member source) do
   not depend on timing evidence and are reported even when a record's
   availability is UNKNOWN.

## Coverage rule (read before wondering why a decision is INDETERMINATE)

When a decision supplies lineage, each feature in its manifest needs at least
one row. A feature's rows must bind to every source NODE reachable through
its parents — two nodes providing the same field are two branches, and each
needs its own bound row. Each missing feature or branch produces
`MISSING_LINEAGE` (INDETERMINATE). Scope the manifest to the features the
decision actually uses.

## Known boundaries (by design)

- `inclusive` cutoff policy must be chosen explicitly with ordering
  evidence; the default is `strict_before`.
- `asof_select` returns the latest visible version by *effective* time; it
  does not collapse `supersedes_id` revision chains (the classifier flags
  LATE_REVISION separately).
- Reports carry a random `run_id`, so two runs of the same audit are not
  byte-identical; inputs are bound by SHA-256 hashes instead.
- Performance target (100k facts / 2k decisions / 100 nodes / 500k edges
  ≤ 10 s) was measured on the reference VM documented in `ENVIRONMENT.md`;
  slower machines will be slower. The benchmark log is
  `artifacts/benchmark/benchmark.json`.
- The T013 code review was performed as a separate pass by the same session
  that built the code (plan §8.3 separation not satisfied — see
  `CODE_REVIEW.md`); a genuinely independent review is still recommended
  before relying on the tool for consequential decisions.
