# P045 AsOfFence — Final QA (T015)

Clean-copy verification, 2026-12-10 ~01:50 UTC. The clean copy was produced
with `git archive HEAD` from commit `6c53caa` (T014) into
`~/workspace/p045-establishment/clean-qa/` — i.e. exactly the committed tree,
no working-tree extras — and every §12 gate was re-run there from scratch.

## Commands and results (clean copy)

| Gate | Command | Result |
|---|---|---|
| Install | `uv sync --frozen --all-extras` | installed (dev tools are in the `dev` extra; plain `--frozen` does not install them — see note below) |
| Lint | `uv run ruff check src tests scripts` | All checks passed! |
| Types | `uv run mypy src` | Success: no issues found in 24 source files |
| Tests | `uv run pytest tests/ -q` | 75 passed |
| Oracle self-test | `uv run python scripts/repro_p045.py --self-test` | fixed cases: 60 (leaks=50, clean=10), failures: 0 |
| Benchmark | `uv run python scripts/benchmark_p045.py` | audit 3.746 s (target ≤ 10 s: True); total incl. build 9.726 s; peak RSS 886.1 MB; summary LEAK=1850, CLEAN=0, INDETERMINATE=150, REPLAY_ONLY=0 |
| Demos | `asoffence demo --preset AF-A..AF-F` (6 runs) | AF-A–AF-E LEAK, AF-F CLEAN — all match expected |
| UI smoke | `uv run python scripts/smoke_ui.py` | HTTP 200 in 6.0 s, 7863 bytes; PASS (localhost-only) |

In-repo numbers for comparison (commit `6c53caa`): 75 tests pass, ruff +
mypy clean, repro 60/0, benchmark audit 3.785 s. The clean-copy numbers agree
(audit 3.746 s vs 3.785 s — same workload, run-to-run variance).

## Notes

- `uv sync --frozen` alone does not install ruff/mypy/pytest: they live in
  the `[project.optional-dependencies] dev` extra. The §12 gate command
  therefore needs `--all-extras` (still `--frozen`, still the locked tree).
  This is a documentation gap in the plan, not a product defect; the
  OPERATIONS.md reproduction steps already use `--frozen --all-extras`.
- The clean copy's `artifacts/benchmark/benchmark.json` was overwritten by
  the clean-copy benchmark run (audit 3.746 s); the in-repo artifact still
  holds the 3.785 s run. Both are within target; the freeze records the
  in-repo numbers.
- No issues found in T015. Nothing changed in the product code during T015;
  the T015 commit contains only this file and `RELEASE_MANIFEST.json`.

## FIX-T013 re-verification (2026-12-10, in-repo, after the independent review)

The independent T013 review (`INDEPENDENT_REVIEW_T013.md`, fresh reviewer
session) returned GO-WITH-FIXES: 1 P1 (F-01, agent-access check ignored
OBSERVED effective time and UNKNOWN basis), 2 P2s (F-02 cross_asset
universe mismatch, F-03 degenerate witness), 3 P3s (F-04 dead
`find_minimal_witness`, F-05 unvalidated `requested_window_start`, F-06
undocumented MISSING_LINEAGE semantics). All six were fixed; the reviewer's
probes were re-run (my_probe.py, my_probe2.py, plus corrected re-runs in
my_probe3.py — see the coordinator handoff). Gates re-run in-repo after
the fix:

| Gate | Command | Result |
|---|---|---|
| Lint | `uv run ruff check src tests scripts` | All checks passed! |
| Types | `uv run mypy src` | Success: no issues found in 24 source files |
| Tests | `uv run pytest tests/` | 91 passed (75 + 16 new FIX-T013 regression/parity tests) |
| Oracle self-test | `uv run python scripts/repro_p045.py --self-test` | fixed cases: 60 (leaks=50, clean=10), failures: 0 |
| Benchmark | `uv run python scripts/benchmark_p045.py` | audit 4.828 s (target ≤ 10 s: True); total incl. build 10.606 s; peak RSS 954.2 MB; summary LEAK=1850, CLEAN=0, INDETERMINATE=150, REPLAY_ONLY=0 |
| Demos | `asoffence demo --preset AF-A..AF-F` (6 runs) | AF-A–AF-E LEAK, AF-F CLEAN — all match expected |
| UI smoke | `uv run python scripts/smoke_ui.py` | HTTP 200 in 4.0 s, 7863 bytes; PASS (localhost-only) |
| Reviewer probes | my_probe.py / my_probe2.py / my_probe3.py | probe2 6/6, probe3 7/7; probe1 30/34 with the 4 remaining FAIL lines caused by probe artifacts (3 descriptive expected strings, 1 known design error already corrected in probe2/probe3) — actual statuses all correct |

Note: the T015 numbers above (75 tests, audit 3.746–3.785 s) are the
pre-FIX-T013 record and are kept as history; the current numbers are this
section and `RELEASE_MANIFEST.json`.

## FIX-R1 re-verification (2026-12-12, after GPT final review R1 FAIL)

GPT R1 returned FAIL (0 P0 / 3 P1 / 6 P2). FIX-R1 closed all three P1s
(Streamlit telemetry opt-out + network gate; `event_time_kind` semantics per
spec §9.2; cross_asset consumer-asset isolation) and the six P2s (universe
membership contract with declared member lists; lineage branch coverage;
temp-upload cleanup; AhaSignals neighbour analysis in
`docs/COMPETITION.md`; raw pytest logs in `artifacts/qa/` + `DAY1_GATE.md`
in the release; dev commands unified on `uv sync --frozen --all-extras`).
An independent Astra review then found two further P1s (universe/kind
uncertainty suppressing confirmed temporal leaks; agent-returned future
records), oracle parity gaps, and gate-enforcement gaps — all fixed and
regression-tested (`tests/unit/test_fix_r1.py`, 27 tests; fail-before log
`artifacts/qa/fix_r1_fail_before.log`). Gates re-run in-repo (Python 3.12.3):

| Gate | Command | Result |
|---|---|---|
| Lint | `ruff check src tests scripts` | All checks passed! |
| Types | `mypy src` | Success: no issues found in 24 source files |
| Tests | `pytest -q` (raw log `artifacts/qa/pytest_fix_r1.log`) | 120 passed, 0 failed (91 + 27 FIX-R1 + 2 F-02 splits) |
| Oracle self-test | `python scripts/repro_p045.py --self-test` | fixed cases: 60 (leaks=50, clean=10), failures: 0 |
| Benchmark | `python scripts/benchmark_p045.py` | audit 8.520 s (target ≤ 10 s: True, exit 0); build 13.019 s; peak RSS 973.2 MB; summary LEAK=1850, CLEAN=0, INDETERMINATE=150. Same-day quieter runs: 5.124 s (independent reviewer) and 5.830 s; contended runs up to 24 s with workload-build time inflated ~4×, i.e. machine contention, and the R1 code measured 20.556 s audit under the same conditions before the witness-cache optimization |
| Demos | `asoffence demo --preset AF-A..AF-F` (6 runs) | AF-A–AF-E LEAK, AF-F CLEAN — all match expected |
| UI smoke | `python scripts/smoke_ui.py` | verified `browser.gatherUsageStats = false`; HTTP 200 in 7.2 s, 7863 bytes; PASS (localhost-only, child-readiness checked) |
| Network gate | `test_p1_01_app_run_makes_no_external_connections` | AppTest run with socket guard: no non-loopback connection attempts |
| Independent review | Astra re-review of FIX-R1 diff | Round 1 FAIL (2 P1, 4 P2, 1 P3) → all fixed; round 2 FAIL (1 P1, 3 P2, 1 P3) → all fixed and regression-tested |

Note: the FIX-T013 numbers above (91 tests, audit 4.828 s) are the R1-freeze
record and are kept as history; the current numbers are this section and
`RELEASE_MANIFEST.json`.

## FIX-R2 re-verification (2026-12-12, after GPT final review R2 FAIL)

GPT R2 returned FAIL (0 P0 / 1 P1 / 5 P2). FIX-R2 closed all six: lineage
rows bind to a concrete source node (`source_node_id`, additive in
`asoffence.lineage/1`; inference only for a unique reachable source;
otherwise `LINEAGE_SOURCE_UNRESOLVED`), branch coverage is per source node,
and the witness BFS targets the bound node — same-named fields from
different source nodes are never merged (P1-R2-01). UNKNOWN availability no
longer hides deterministic asset-isolation findings (P2-R2-01). README
AF-B/AF-C corrected (P2-R2-02); ADR-001 records the record-level
`event_time_kind` contract (P2-R2-03); ADR-002 errata for the frozen plan's
dev commands (P2-R2-04); release files label code / review-pack / freeze
commits distinctly and the generator refuses a dirty `src/` (P2-R2-05).
The pure-stdlib oracle implements the same contract independently.
Regression tests: `tests/unit/test_fix_r2.py` (156 tests; fail-before logs
`artifacts/qa/fix_r2_fail_before.log`, `fix_r2_review_fail_before.log`,
`fix_r2_review2_fail_before.log`, `fix_r2_review3_fail_before.log`,
`fix_r2_review4_fail_before.log`, `fix_r2_review5_fail_before.log`,
`fix_r2_review6_fail_before.log`, `fix_r2_review7_fail_before.log`,
`fix_r2_review8_fail_before.log`, `fix_r2_review9_fail_before.log`,
`fix_r2_review10_fail_before.log`, `fix_r2_review11_fail_before.log`,
`fix_r2_review12_fail_before.log`, `fix_r2_review13_fail_before.log`,
`fix_r2_review14_fail_before.log`, `fix_r2_review15_fail_before.log`,
`fix_r2_review16_fail_before.log`, `fix_r2_review17_fail_before.log`,
`fix_r2_review18_fail_before.log`, `fix_r2_review19_fail_before.log`,
`fix_r2_review20_fail_before.log`, `fix_r2_review21_fail_before.log`,
`fix_r2_review22_fail_before.log`, `fix_r2_review23_fail_before.log`,
`fix_r2_review24_fail_before.log`).

An independent Astra review of the FIX-R2 diff then ran three rounds.
Round 1 FAIL (3 P1 / 2 P2): one record bound to two source nodes could
satisfy both vendor branches (now contradictory lineage —
`LINEAGE_SOURCE_UNRESOLVED`, covers no branch); source nodes accepted as
lineage endpoints could audit vacuously CLEAN (now rejected at validation,
`MISSING_LINEAGE` at classify level); UNKNOWN_AVAILABILITY witnesses
dropped the bound source node (now the full bound witness); explicit
invalid bindings could receive the wrong diagnostic (now judged first).
Round 2 FAIL (1 P1 / 1 P2): CSV value stripping could silently retarget a
padded identifier (`" EA"` → `"EA"`) and turn a LEAK into CLEAN (CSV
values are now preserved verbatim; padded enum/timestamp values fail
validation); contradiction demotion skipped already-unresolved rows (now
covers every resolved row for a conflicted record). Round 3 FAIL (4 P1),
all input-layer: duplicate CSV headers (exact or whitespace-normalized)
silently overwrote lineage evidence (now rejected); duplicate JSON object
keys silently replaced evidence (now rejected in JSONL, manifest, and
universe JSON); unterminated CSV quoting could absorb a subsequent row
(now strict parsing with a loader error; terminated multiline quotes
still load); sub-microsecond timestamps were truncated to microseconds,
which could move an availability across an inclusive cutoff (now rejected
at the model boundary, in nanosecond Parquet columns, and in the oracle;
all-zero trailing fractions stay accepted). Round 4 FAIL (5 P1 / 1 P2):
DST-fallback timestamps sharing one tzinfo compared by wall clock (all
timestamps now normalize to UTC at the model boundary); string-encoded
epoch milliseconds bypassed the precision guard (ISO-8601 syntax now
enforced before coercion); short CSV rows shifted values into the wrong
columns (rows must match the header width); a future-only or unbounded
agent window escaped the window check (every supplied endpoint is now
judged); impossible agent chronology (`requested_at > returned_at`) is
rejected at the model boundary; fact `value` is a required finite scalar.
Round 5 FAIL (2 P1): nanosecond-carrying Python timestamps
(`pandas.Timestamp`) were accepted and then truncated by serialization,
flipping a verdict (sub-microsecond datetime instances are now rejected
and accepted timestamps are stored as plain UTC datetimes); core and
oracle disagreed on accepted timestamp spellings (one explicit ISO-8601
grammar now governs both parsers, the oracle validates `requested_at`
and agent chronology, and period dates use the ISO calendar grammar with
ordering enforced). Round 6 FAIL (2 P1 / 3 P2 / 1 P3): offset seconds in
the published grammar were accepted by the oracle but rejected by
Pydantic (offset seconds removed from the grammar — both parsers now
reject); unvalidated model assignment let a plain string stand in for an
enum and silently change semantics (all models now validate assignment);
the oracle accepted invalid period dates and reversed agent windows on
raw input (now validated); multi-record supersession cycles passed
validation (cycle detection added in core and oracle); numeric coercion
rounded typed values (`np.int64(2**53+1)` → float, `Decimal` → float)
(values now convert losslessly or are rejected); a boolean was accepted
as a feature window (strict int). Round 7 FAIL (6 P1 / 4 P2): in-place
collection mutation and Pydantic's retention of model-validator-rejected
values could leave a live bundle in an invalid state that still audited
CLEAN (the audit boundary now revalidates the manifest and agent
accesses, and `validate_bundle` re-checks fact cross-field invariants);
a valid 1,100-record supersession chain crashed the recursive cycle
detector (iterative now); the oracle silently overwrote duplicate
record/feature/decision IDs, accepted dangling or cyclic manifest
graphs, and certified incomplete agent evidence (all rejected now);
the oracle accepted impossible calendar dates, out-of-range UTC
offsets, unvalidated timestamps in unconsumed fields, and invalid enum
values (all validated now); exact real values (`Fraction`,
`np.longdouble`) could still round through `float()` (conversion now
requires exact representability). Round 8 FAIL (5 P1 / 1 P2): the
audit-boundary fact checks had diverged from the model validator (the
PREANNOUNCED_SCHEDULE invariant was missing) — both now share one
invariant definition; the mutable universe mapping was outside
revalidation, letting a string member list pass membership by substring
matching (mapping now revalidated in core and oracle); model subclasses
with relaxed field types could preserve values the base models coerce
(subclass instances are normalized to their base models at the audit
boundary); the oracle certified evidence with missing required fields,
wrong collection shapes, and an invalid feature scope (the oracle now
runs an explicit raw-schema validation phase mirroring the core
models). Round 9 FAIL (2 P1 / 3 P2): subclass normalization through
`model_dump()` dropped `exclude=True` fields and fabricated resolved
bindings (reconstruction now reads live base-model attributes, never
serialization); `model_copy(update=...)` could place wrong-typed values
on exact-type instances past the fast path (runtime field types are now
verified before the fast path is taken); the oracle accepted explicit
null and conflicting manifest schema aliases and omitted several
field-type checks (closed); window-only agent violations arbitrarily
blamed the first returned record (they now name no record). Round 10
FAIL (2 P1 / 1 P2 / 1 P3): the fast path accepted non-normalized
tz-aware datetimes, reopening the DST-fold comparison defect (fast path
now requires plain UTC instants); empty identifiers passed the runtime
type checks (nonempty identifiers enforced); nonfinite values and
invalid optional metadata survived (finiteness and metadata types
checked); non-model collection elements escaped as AttributeError
(collection shapes now validated with consistent ValueErrors). Round 11
FAIL (2 P1 / 2 P2 / 2 P3): a dictionary manifest bypassed nested
feature-node revalidation (nodes now rebuilt on both manifest paths);
an audit of zero decisions produced an overall CLEAN report (zero-
decision bundles are rejected, and an empty report is never CLEAN);
Markdown rendering interpolated untrusted identifiers raw, letting
embedded newlines fabricate decision headings (all display strings
escaped); nested iterators made audit results non-repeatable (list
fields must hold concrete lists); wrong-model elements and
structurally invalid report JSON escaped as implementation exceptions
(consistent ValueErrors / input-error exit code). Round 12 FAIL
(1 P1 / 3 P2 / 2 P3): list subclasses with overridden iteration could
drop stored elements during reconstruction (the audit boundary now
requires concrete built-in lists and dicts throughout, including
universe membership); the report consumer rendered status/summary
values contradicting the decisions (reports are now structurally
validated and reconciled against their decisions before rendering);
Unicode line separators and angle-bracket markup survived Markdown
escaping (normalized/escaped); malformed CSV headers escaped as
tracebacks (input-error handling covers header parsing). Round 13 FAIL
(2 P1 / 2 P2 / 3 P3): string subclasses with custom equality reached
identifier lookups (identifiers now require concrete strings, and
rebuilds normalize string values to plain str); a string witness_path
rendered as per-character vertices (witness structure validated);
decision statuses contradicting their own violations rendered as
CLEAN (decision statuses, feature aggregates, summary keys, duplicate
decision IDs, numeric fields and the limitations statement are now
reconciled); malformed report fields, non-object feature JSON and
filesystem errors escaped as tracebacks (consistent input-error
handling). Round 14 FAIL (1 P1 / 2 P2 / 2 P3): the oracle still
accepted string subclasses with custom equality (raw input now
normalized to plain strings, mirroring the core boundary); unknown
violation classes were accepted as established leaks (class membership
required); malformed provenance metadata (hash syntax, config type,
run id, generation timestamp) passed report validation (validated);
feature violation counts accepted booleans/floats (concrete integers
required); the UI smoke check crashed on invalid UTF-8 config
(handled). Round 15 FAIL (3 P1 / 3 P2): string subclasses overriding
`__str__` defeated `str()` normalization in both core and oracle
(normalization now joins the underlying characters, preserving
spelling); the report command accepted witness paths contradicting
their declared feature/record endpoints (endpoints validated); the
Streamlit UI kept a stale CLEAN verdict after switching presets
(results are invalidated when inputs change) and left audit-time
validation errors uncaught (handled with user-facing errors); an
empty agent record list lost its LINEAGE_INCOMPLETE reason when the
window also crossed (completeness now evaluated independently). All
findings fixed and regression-tested; the final round verdict is
recorded in `FIX_R2_REVIEW.md`. Round 16 FAIL (3 P1 / 1 P2): the
join-based string normalization consumed overridden `__iter__`
(normalization now reads the stored spelling via `str.__str__` in
core and oracle); report witness paths could repeat DAG nodes or
collapse feature/record into one step (structural witness validation
added); a preset construction failure retained stale UI session state
(cleared on invalid input). Round 17 FAIL (2 P1 / 1 P2): the
single-decision replay selector was not normalized, so a str subclass
with custom equality could select and label the wrong decision (the
selector is now normalized and the canonical decision id used
throughout); unresolved-lineage findings could claim a fabricated
intermediate source node in imported reports (class-specific witness
shapes enforced); upload I/O failures escaped the UI error handler
and retained stale state (OSError handled, state cleared on
incomplete input). Round 18 FAIL (2 P1 / 3 P2): direct witness
lookups passed caller identifiers into graph caches unnormalized, so
a str subclass poisoned subsequent lookups (witness and graph
arguments now normalized); imported reports could carry contradictory
witnesses for findings sharing one binding (per-decision witness
consistency enforced); direct visibility APIs silently used PUBLIC
semantics for wrong-typed copied decisions (decision field types
validated at entry); graph construction silently overwrote duplicate
feature definitions (rejected); `asof_select` matched assets through
caller-defined equality (selector arguments normalized). Round 19
FAIL (2 P1 / 4 P2): direct `audit_lineage` calls bypassed the
audit-boundary normalization, accepting another decision's lineage
through custom string equality and applying PUBLIC semantics to a
copied OBSERVED decision (direct classification now normalizes and
re-resolves the decision, with an internal trusted fast path for
`audit_bundle`); the round-18 witness-consistency rule rejected a
legitimate mixed resolved/unresolved report (only contradictory
resolved paths are now rejected); visibility entry points accepted
wrong-typed copied facts (fact types and invariants validated);
`validate_bundle` raised AttributeError on copied fields despite its
never-raise contract (field-type guards return validation errors);
graph construction accepted source nodes with parents (node
invariants rechecked in graph construction and bundle validation).
Round 20 FAIL (2 P1 / 3 P2): direct classification trusted a
caller-supplied stale graph (the graph is now rebuilt from the
normalized manifest for direct callers, and bundle validation runs
before classification); duplicate record ids silently overwrote
evidence in direct classification (validation rejects them);
`validate_bundle` still raised on 50 malformed copied-model mutations
(structural guards now exclude malformed items from every reference
check); graph construction accepted invalid copied node kinds,
windows and scopes (node field types validated); the DuckDB resolver
accepted malformed fact identifiers (shared fact field-type
validation at visibility entry points). Round 21 FAIL (0 P1 / 3 P2 /
1 P3): `validate_bundle` and `normalize_bundle` raised AttributeError
on non-Bundle inputs and deleted model attributes (outer type guards
and attribute-tolerant field checks added); graph construction
leaked exceptions for malformed manifest containers (container
guards added); visibility constructors silently discarded one-shot
iterators (inputs materialized once); standalone validation accepted
an invalid manifest schema (schema checked). All findings fixed and
regression-tested; the final round verdict is recorded in
`FIX_R2_REVIEW.md`. Round 22 FAIL (1 P1 / 3 P2): normalization
replaced deleted nullable evidence with None, certifying CLEAN
(reconstruction now rejects missing declared attributes on model
instances); deleted top-level Bundle fields still escaped validation
and normalization (presence guards added); visibility guards raised
AttributeError on deleted temporal attributes (missing-attribute
checks raise ValueError); Bundle-subclass normalization consumed
nested iterators before container checks (non-concrete containers
rejected before reconstruction). All findings fixed and
regression-tested; the final round verdict is recorded in
`FIX_R2_REVIEW.md`. Round 23 FAIL (1 P1 / 1 P2): a `PydanticUndefined`
sentinel stored as a declared field value passed presence checks and
was silently replaced by defaults during reconstruction, erasing
evidence (undefined sentinels now rejected in reconstruction and in
the subclass container screen); Bundle-subclass normalization leaked
AttributeError for deleted nested attributes (nested field presence
checked before Pydantic reconstruction). Round 24 FAIL (1 P1 / 2 P2):
ordinary assignment of `PydanticUndefined` was consumed as an omitted
field and replaced by defaults, discarding evidence (all input
models now reject undefined sentinels at construction and on
assignment); raw manifest reconstruction accepted an undefined schema
value (covered by the same model-level rejection); damaged
`__pydantic_fields_set__` metadata leaked AttributeError from
normalization (the normalized bundle is now constructed independently
of the original metadata). Round 25: **PASS (0 P0 / 0 P1 / 0 P2 /
0 P3)** — no new defects reproduced; round-24 closures verified under
additional mutation/reconstruction probes and a 108-scenario
classification matrix. The full 25-round record is in
`FIX_R2_REVIEW.md`.

Gates re-run in-repo (Python 3.12.3):

| Gate | Command | Result |
|---|---|---|
| Lint | `ruff check src tests scripts` | All checks passed! |
| Types | `mypy src` | Success: no issues found in 24 source files |
| Tests | `pytest -q` (raw log `artifacts/qa/pytest_fix_r2.log`, JUnit `artifacts/qa/pytest_fix_r2_junit.xml`) | 276 passed, 0 failed (120 + 156 FIX-R2) |
| Oracle self-test | `python scripts/repro_p045.py --self-test` | fixed cases: 60 (leaks=50, clean=10), failures: 0 |
| Benchmark | `python scripts/benchmark_p045.py` | audit 6.652 s (target ≤ 10 s: True, exit 0); build 7.548 s; peak RSS 1018.3 MB; summary LEAK=1850, CLEAN=0, INDETERMINATE=150. Recorded at load 2.76 on a shared VM; other same-day runs measured 5.200–9.955 s audit, and heavily contended runs measured 11.3–17.0 s with build inflated to 10.5–15.0 s (machine contention; workload build is engine-independent) |
| Demos | `python scripts/repro_p045.py --preset AF-A..AF-F` | AF-A–AF-E LEAK (AVAILABILITY_AFTER_CUTOFF / FUTURE_EVENT / CROSS_ENTITY / LATE_REVISION / AGENT_WINDOW_MISMATCH), AF-F CLEAN |
| UI smoke | `python scripts/smoke_ui.py` | verified `browser.gatherUsageStats = false`; HTTP 200 in 1.5 s, 7863 bytes; PASS (localhost-only) |
| Network gate | `test_p1_01_app_run_makes_no_external_connections` | AppTest run with socket guard: no non-loopback connection attempts |
| Independent review | Astra review of FIX-R2 diff | Round 1 FAIL (3 P1, 2 P2) → all fixed; round 2 FAIL (1 P1, 1 P2) → all fixed; round 3 FAIL (4 P1) → all fixed; round 4 FAIL (5 P1, 1 P2) → all fixed; round 5 FAIL (2 P1) → all fixed; round 6 FAIL (2 P1, 3 P2, 1 P3) → all fixed; round 7 FAIL (6 P1, 4 P2) → all fixed; round 8 FAIL (5 P1, 1 P2) → all fixed; round 9 FAIL (2 P1, 3 P2) → all fixed; round 10 FAIL (2 P1, 1 P2, 1 P3) → all fixed; round 11 FAIL (2 P1, 2 P2, 2 P3) → all fixed; round 12 FAIL (1 P1, 3 P2, 2 P3) → all fixed; round 13 FAIL (2 P1, 2 P2, 3 P3) → all fixed; round 14 FAIL (1 P1, 2 P2, 2 P3) → all fixed; round 15 FAIL (3 P1, 3 P2) → all fixed; round 16 FAIL (3 P1, 1 P2) → all fixed; round 17 FAIL (2 P1, 1 P2) → all fixed; round 18 FAIL (2 P1, 3 P2) → all fixed; round 19 FAIL (2 P1, 4 P2) → all fixed; round 20 FAIL (2 P1, 3 P2) → all fixed; round 21 FAIL (0 P1, 3 P2, 1 P3) → all fixed; round 22 FAIL (1 P1, 3 P2) → all fixed; round 23 FAIL (1 P1, 1 P2) → all fixed; round 24 FAIL (1 P1, 2 P2) → all fixed; round 25 PASS (0/0/0/0); final round recorded in `FIX_R2_REVIEW.md` |

Note: the FIX-R1 numbers above (120 tests) are the R2-freeze record and are
kept as history; the current numbers are this section and
`RELEASE_MANIFEST.json`.
