# P045 AsOfFence — Independent T013-style review (FRESH reviewer)

- Reviewer: a fresh subagent session with no prior involvement in this build.
  The builder's own T013 (CODE_REVIEW.md) does not count as independent; this
  review supplies the independent pass the factory requires. The builder's
  separation caveat (their caveat 1) is closed by this review.
- Spec read first, in full: `~/workspace/verify/p045/PROJECT_BOOK.md`
  (SHA-256 `9a61750118d0f55af5fc1ceff2c8efa6608ea869d53b93161c7e4c929e7649f6`)
  and `IMPLEMENTATION_PLAN.md` (SHA-256
  `e71bdfc4e36abf49603c904008996d38f0fca9dbadce6d60ba4bd3979c402cc2`) — both
  hashes match the Day-1 gate record.
- Freeze reviewed: git commit `1dc509f76028761979f07195f8e73595585ca807`, tree
  clean at review time (verified by me; my benchmark run temporarily modified
  `artifacts/benchmark/*.json|log`, restored with `git checkout --`, tree clean
  again). Source zip SHA-256 `31dc1c909f224b268d626ad0b9fc96cc0343fb78a9fbf3dcc23a21691ba60e64`,
  1,092,611 B, 125 entries — verified by me; `SHA256SUMS` inside the zip:
  **124/124 match, 0 mismatches**. REVIEW_PACK_01.md embeds all 24
  `src/asoffence/**/*.py` files: **24/24 verified** (19 byte-exact; the 5
  empty `__init__.py` files match the empty-file SHA-256).
- I wrote no business code and modified no source. All findings are report-only.

## Verdict: GO-WITH-FIXES

One genuine P1 (a false-CLEAN hole through the agent-access channel in
OBSERVED mode) plus two P2s. The primary lineage audit path is correct: all
60 fixed cases pass, oracle parity is 100%, all gates I re-ran are green, and
the R-01 fix is confirmed by live reproduction. The P1 fix is small and
precisely scoped (one function, `classify.py::_agent_mismatch`, plus
regression tests). Recommendation: fix F-01 (and preferably F-02/F-03),
re-run my probes + the full suite, re-freeze, then send R1. Do not present
the current freeze to GPT as clean without at least disclosing F-01 in the
R1 brief — it is a real false-CLEAN path, not a cosmetic issue.

## Gates observed by me (not the builder's word)

| Gate | Observed |
|---|---|
| `pytest` full suite | **75 passed in 42.13s, exit 0** (run with `-o addopts=''`; see note below on `-q`) |
| `scripts/repro_p045.py --self-test` | **60 fixed cases (50 leaks / 10 clean), 0 failures, exit 0** |
| `ruff check src tests scripts` | **All checks passed!** |
| `mypy src` | **Success: no issues found in 24 source files** |
| `scripts/benchmark_p045.py` | **audit 4.107s (target ≤10s: True)**, build 6.675s, total 10.782s, peak RSS 874.9 MB, summary LEAK=1850 CLEAN=0 INDETERMINATE=150 REPLAY_ONLY=0 — matches the freeze record's counts |
| `asoffence demo` AF-A..AF-F | **AF-A–AF-E LEAK, AF-F CLEAN — all match expected** |
| `scripts/smoke_ui.py` | **HTTP 200 in 4.1s, PASS, localhost-only** |
| Oracle independence | `tests/oracle/oracle.py` imports only stdlib (`collections`, `datetime`); imports nothing from `asoffence`. Parity tests pass inside the 75. |
| Security grep over `src/` | No `socket|urllib|requests|httpx|subprocess|eval(|exec(|__import__|os.system` hits (only local `open()` file reads; the word "requests" inside a preset description string). No user Python executed. UI binds 127.0.0.1; OPERATIONS.md explicitly warns against 0.0.0.0. |
| De-dup boundaries | No "TradingAgents lacks PIT" claim anywhere; every "pre-training memory" hit is a limitation disclaimer stating the tool does NOT detect it. |

Note on pytest `-q`: in this environment the `-q` runs printed the progress
dots but no trailing summary line (file ended after `[100%]`), while the
non-quiet run printed `75 passed in 42.13s`. Exit code was 0 in all runs.
OPERATIONS.md tells verifiers to expect "75 tests pass" from `pytest -q`;
with this environment's behaviour a verifier sees no summary line. Cosmetic,
environment-side — but a future verifier should run without `-q` or check the
exit code.

## Adversarial probes (mine, 34 + 7 re-runs — all different from the builder's)

Probe scripts: `~/workspace/p045-establishment/handoff/my_probe.py` (34 cases)
and `my_probe2.py` (7 corrected re-runs). First run: 29/34 PASS; 4 of the 5
"FAIL"s were probe-design errors on my side (uncovered features / wrong
finding selected) and were corrected and re-run. Final tally of genuine
code behaviour: **36 pass, 3 fail** (P1r, P3r, P2 — the three findings below),
plus P5r which passes on verdict but exposes the degenerate-witness issue
(F-03).

| # | Case | Expected (spec) | Actual |
|---|---|---|---|
| P1r | Agent returns record in OBSERVED mode whose `ingested_at` is after the decision (available before) | LEAK / AGENT_WINDOW_MISMATCH | **CLEAN, no finding — F-01** |
| P1rc | Control: same, ingested before decision | CLEAN | CLEAN ✓ |
| P1c | Agent returns record whose `available_at` is after decision | LEAK | LEAK ✓ |
| P2 | `cross_asset` feature (universe U1) used in a decision in universe U2 | flagged (LEAK or INDETERMINATE) | **CLEAN, no flag — F-02** |
| P2c | Control: matching universe | CLEAN | CLEAN ✓ |
| P3r | Agent returns a record with UNKNOWN availability basis | INDETERMINATE (never CLEAN) | **CLEAN, no finding/reason — F-01** |
| P3rc | Control: agent returns known-available record | CLEAN | CLEAN ✓ |
| P4a–e | Non-UTC offsets (`+02:00`): Python `is_eligible` vs DuckDB resolver vs `VisibleCounter` | agree | agree ✓ (both modes) |
| P5r | Late lineage record whose field has no DAG source node | LEAK, witness is a real DAG path | LEAK ✓ but witness is degenerate `['eps_ttm','FR']` — **F-03** |
| P6 | Duplicate `available_at` tie-break in `asof_select` | deterministic | deterministic, `F-B` both orders ✓ |
| P7 | **R-01 live repro**: `asof_select` OBSERVED picks effective-latest RA (avail 10:00/ing 10:05) over RB (10:02/10:02) | RA | **RA ✓ — R-01 confirmed fixed** |
| P8a/b | Boundary: eff == decision, strict → LEAK; inclusive → CLEAN | as stated | as stated ✓ |
| P9 | PROXY record after cutoff → LEAK + proxy warning | LEAK + warning | LEAK + warning ✓ |
| P10a/b/c | 3-revision chain (V1,V2 eligible; V3 late): lineage→V3 LATE_REVISION; →V2 CLEAN; →V1 CLEAN | as stated | as stated ✓ |
| P11a–e | Validation fail-closed: naive datetime, duplicate record_id, dangling lineage ref, DAG cycle, UNKNOWN carrying `available_at` | ValueError | ValueError, correct messages ✓ |
| P12 | `consumer_asset_id` mismatch only (fact asset matches) | CROSS_ENTITY | LEAK / CROSS_ENTITY ✓ |
| P13 | `event_time` after decision, `available_at` before | FUTURE_EVENT | LEAK / FUTURE_EVENT ✓ |
| P14 | OBSERVED lineage fact missing `ingested_at` | INDETERMINATE | INDETERMINATE / UNKNOWN_AVAILABILITY ✓ |
| P15 | Lineage covers only one of two features | INDETERMINATE (MISSING_LINEAGE) | INDETERMINATE ✓ |
| P16 | Empty bundle | no crash, all-zero summary | all-zero ✓ |
| P17/r | BFS tie-break deterministic + lexicographic; classify witness == `find_minimal_witness` | as stated | as stated ✓ |
| P18 | Same facts: PUBLIC CLEAN / OBSERVED LEAK | as stated | as stated ✓ |
| P19 | `asof_select` picks latest `available_at`, not newest revision | RV1 (avail 10:05) over RV2 (rev 2, avail 10:02) | RV1 ✓ |

## Findings

### F-01 (P1) — Agent-access check ignores OBSERVED effective time and UNKNOWN basis → false CLEAN

- Evidence: `src/asoffence/core/classify.py:239-258` (`_agent_mismatch`).
  It checks only `returned_at > decision_time`, `requested_window_end >
  decision_time`, and `fact.available_at > decision_time` for returned
  record ids. It never computes the OBSERVED effective time
  `max(available_at, ingested_at)` and never looks at `availability_basis`.
- Reproductions (probes P1r, P3r, both with lineage fully covered so the
  status is not masked by MISSING_LINEAGE):
  - OBSERVED decision 2025-02-13T20:00Z; record F1 `available_at`
    2025-02-13T10:00Z, `ingested_at` 2025-02-13T11:00Z; agent returns F1 at
    10:25 with window ending 10:25. Per spec §9.1 the effective time is
    11:00 — the agent could not actually have had F1 — yet the audit
    returns **CLEAN** with zero findings. The control (ingested 10:20) is
    also CLEAN, proving the check is blind to `ingested_at` entirely.
  - Same setup with an UNKNOWN-basis record returned by the agent:
    **CLEAN** with zero findings/reasons, violating the §0.4 global
    contract ("不把时间未知的数据判为安全；未知必须输出 INDETERMINATE").
- Why the suite misses it: the oracle (`tests/oracle/oracle.py`) implements
  the same available_at-only agent check, so parity tests pass; no test
  covers an agent access with an OBSERVED-mode `ingested_at` or an UNKNOWN
  returned record (grep for `AGENT_WINDOW_MISMATCH` in `tests/` finds only
  oracle/fixture references). The AF-E preset exercises only the window-end
  rule.
- Impact: confined to the agent-access channel (FR14, P1 priority). The
  primary lineage path handles OBSERVED/UNKNOWN correctly (probes P14, P18).
  But agent accesses are a documented audit input (§5.1 goal 5, §10.5), and
  the OBSERVED mode exists precisely to catch "public but not yet ingested"
  — this hole defeats it for exactly the AF-E class of case.
- Fix: in `_agent_mismatch`, take the decision's mode; for each returned
  record compute `effective_available_at(fact, decision.visibility_mode)`;
  if the fact's basis is UNKNOWN or the effective time is None → add an
  INDETERMINATE reason (`UNKNOWN_AVAILABILITY:<rid>`); if the effective time
  is after the decision time → AGENT_WINDOW_MISMATCH (LEAK). Mirror the fix
  in the oracle and add regression tests for both reproductions (OBSERVED
  ingested-after + UNKNOWN returned record) plus the two controls.

### F-02 (P2) — `cross_asset` universe mismatch is never checked

- Evidence: `src/asoffence/core/classify.py:110-118` — the scope check only
  fires for `same_asset`. A `cross_asset` feature is never checked at all:
  no comparison of `decision.universe_id` vs the feature's `universe_id`,
  and no membership test.
- Reproduction (probe P2): feature `x_eps`, `cross_asset`, `universe_id`
  "U1"; decision in universe "U2"; source record from MSFT consumed by an
  AAPL decision → **CLEAN**, zero findings/reasons. Control with matching
  universe (P2c) is also CLEAN, so the check is absent, not merely loose.
- Scope note, stated fairly: the full membership test ("source asset must
  belong to the feature's declared cross-section set", spec §4.5) is
  unimplementable as specified — no input carries the universe member list,
  and LIMITATIONS.md item 6 already documents that the tool "cannot
  enumerate the true universe". What is checkable with existing data is the
  `universe_id` mismatch between decision and feature, and that is neither
  checked nor documented. A feature defined over U1 being consumed by a
  decision in U2 means the audit cannot verify the source asset belongs to
  the decision's universe — fail-closed says INDETERMINATE at minimum.
- Fix (code): if a `cross_asset` lineage row's feature `universe_id` differs
  from the decision's `universe_id` (when both are present), emit an
  INDETERMINATE reason (or CROSS_ENTITY); document the behaviour.
  Fix (spec): a future spec version should define the universe member-list
  input if true membership checking is wanted; until then the id-mismatch
  check plus the existing LIMITATIONS.md note is the honest boundary.

### F-03 (P2) — Witness path degenerates when the lineage record's field has no DAG source node

- Evidence: `src/asoffence/core/graph.py:56-72`
  (`shortest_path_to_field` returns `[start]` when no source node matches
  the field) combined with `src/asoffence/core/classify.py:96-104`
  (appends the record id unconditionally).
- Reproduction (probe P5r): lineage row `eps_ttm → FR` where FR's field is
  "revenue" and the DAG has no "revenue" source node; FR is late, so the
  verdict is correctly LEAK / AVAILABILITY_AFTER_CUTOFF — but the witness
  is `['eps_ttm', 'FR']`, a one-edge "path" that does not exist in the DAG.
  Spec §4.7 defines the witness as the BFS path "从目标特征向上游依赖图"
  (through the manifest DAG) to the source node; when the BFS finds
  nothing, the tool silently emits the lineage edge as if it were a DAG
  path. The verdict is right; the evidence is misleading, and the deeper
  issue is that a lineage row asserting a dependency the manifest does not
  model is accepted without any structural check.
- Fix (either): (a) validate at audit time that every lineage record's
  field resolves to a DAG source node reachable from the row's feature, and
  fail closed with a distinct finding/reason when it does not; or (b) mark
  such witnesses explicitly as lineage-only (no DAG path). Option (a) is
  the fail-closed one and matches the §0 "prefer INDETERMINATE" stance.

### F-04 (P3) — `find_minimal_witness` is dead code in the audit path; signature differs from plan §5.2 (disclosed)

- Evidence: `src/asoffence/core/classify.py:30` imports it only for
  re-export; `_classify_row` (lines 90-104) duplicates the one-liner inline
  via `graph.shortest_path_to_field`. The public API per plan §5.2 is
  `find_minimal_witness(graph, finding)`; the implementation takes
  `(graph, feature_id, record_id, record_field)` — disclosed in
  `witness.py` and CODE_REVIEW.md, and the returned path is identical
  (verified by probe P17r: classify witness == `find_minimal_witness`
  output). Risk is drift: a future change to one copy would silently
  diverge from the other.
- Fix: have `_classify_row` call `find_minimal_witness` (single source of
  truth). The signature difference itself needs no code change — the
  docstring justification (a Finding does not carry the record's field) is
  sound — but record it as an accepted deviation in the R1 brief, as the
  builder already does.

### F-05 (P3) — `requested_window_start` is never validated or checked

- Evidence: `src/asoffence/core/models.py` (`AgentAccess`) does not require
  `requested_window_start <= requested_window_end`, and
  `classify.py::_agent_mismatch` only checks `requested_window_end`. An
  access with a nonsense window (start after end) is accepted as-is.
  Cosmetic; fix by adding a model validator (`window_start <= window_end`
  when both present).

### F-06 (P3) — MISSING_LINEAGE semantics: every manifest feature needs lineage per decision

- Evidence: `classify.py:126-140` — when a decision has any lineage rows,
  every `kind == "feature"` node not covered gets a MISSING_LINEAGE finding
  (→ INDETERMINATE). The oracle shares this semantics, so parity holds, and
  the direction is fail-closed (safe per §0.4). But the frozen spec never
  states this rule explicitly, and its consequence is strong: a manifest
  with 100 features and decisions that legitimately use 5 each can never
  produce CLEAN. Worth one explicit sentence in LIMITATIONS.md so users do
  not read INDETERMINATE-everywhere as a bug. No code change required.

### Already-known P3 notes (builder's R-02–R-06, R-08 — verified, agree, no action)

- `validate.py` compares availability basis by string value (works; stylistic).
- `assert` in `Decision._tz_aware` (`models.py`): harmless — Pydantic rejects
  `None` before the validator runs.
- Report `run_id` is random (`report_writer.py`): reports are not
  byte-reproducible run-to-run, but inputs are bound by SHA-256 and verdicts
  are deterministic. Acceptable.
- `classify.py` re-exports `find_minimal_witness` (see F-04).
- `VisibleResolver` executemany fallback is slow (~85 s/100k rows) but nearly
  unreachable (pyarrow is a runtime dependency); kept for correctness.
- BFS queue holds full path lists (`graph.py`): fine at the 100-node scale.

## Disclosed caveats — checked honestly

1. **(a) `find_minimal_witness` signature** — confirmed differs from plan
   §5.2; the docstring justification is sound and the returned path is
   identical (probe P17r). See F-04 for the dead-code half.
2. **(b) CLI `--mode` lowercase** — confirmed: `cli.py` choices are
   `["public", "observed"]`, converted with `.upper()`; per frozen contract
   §5.4. Correct.
3. **(c) Benchmark target applies to the audit engine run** — confirmed by
   my own run: audit 4.107s ≤ 10s; build 6.675s reported separately.
   Correct and honestly reported.
4. **(d) R-01 fix** — confirmed by live reproduction (probe P7): after the
   fix `asof_select` in OBSERVED mode picks RA (effective 10:05) over RB
   (effective 10:02). The regression test exists
   (`tests/unit/test_replay.py::test_asof_select_observed_uses_effective_time`)
   and passes inside the 75. No new P0/P1 was introduced by the fix — the
   only behavioural change is the sort key, and the oracle (which never used
   `asof_select`) is unaffected.

## Acceptance-criteria check (PROJECT_BOOK §13 / plan §15)

| Criterion | Result |
|---|---|
| 60 fixed cases, oracle对照 | 60/60, 0 failures (observed) |
| 50/50 leaks detected, 0/10 false positives | pass (repro + parity) |
| UNKNOWN → INDETERMINATE, never CLEAN | pass via lineage (P14); **fails via agent-access channel (F-01)** |
| Cross-asset isolation | undeclared cross-asset caught (P12, AF-C); **declared cross_asset universe mismatch not caught (F-02)** |
| Revision replay | pass (P10 3-chain) |
| Oracle 100% parity | pass (60 cases + 6 presets, inside the 75) |
| 1,000 fixed-seed property cases (seed 20261210) | pass (200/200/200/400 in `tests/properties/test_properties.py`, inside the 75) |
| Offline / no network | pass (grep + security tests + UI smoke localhost-only) |
| Performance ≤10s audit (100k facts / 2k decisions / 100 nodes / 500k edges) | pass — audit 4.107s observed by me |
| FR01–FR15 | pass except FR14 (agent access — F-01) and FR08/FR10 partials (F-02/F-03) |
| Windows/macOS | NOT_TESTED (documented limitation, accepted) |

## Files

- This review: `~/workspace/p045-establishment/handoff/INDEPENDENT_REVIEW_T013.md`
- Probes: `~/workspace/p045-establishment/handoff/my_probe.py`,
  `~/workspace/p045-establishment/handoff/my_probe2.py`
- Freeze record: `~/workspace/p045-establishment/FREEZE.md`
- Builder review (not independent): `~/workspace/p045-establishment/P045-asof-fence/CODE_REVIEW.md`
