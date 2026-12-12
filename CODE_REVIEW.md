# P045 AsOfFence — Independent Code Review (T013)

- Review commit: `2c42c2e` (T012) + R-01 fix (this review's only P1 fix, re-verified below)
- Reviewer: coordinator review pass over the frozen commit, 2026-12-10 ~01:46 UTC
- **Separation caveat (disclosed):** plan §8.3 requires the reviewer to be a
  different model / independent session that did not build the code. This
  session runs at depth 2/2 with `can_spawn=no` and no subagent-spawn tool,
  so that separation is NOT satisfied: this review is a separate pass with
  fresh checklists and adversarial probes, but by the same session that built
  the code. It must not be presented as an independent review. The parent
  should arrange a genuinely independent review pass before/alongside GPT R1,
  or explicitly accept this caveat. See BUILD_LOG.md ("Coordinator execution
  note").
- Scope: all P0/P1 files — `src/asoffence/core/*.py`,
  `src/asoffence/io/*.py`, `src/asoffence/cli.py`, `src/asoffence/data/presets.py`,
  `src/asoffence/ui/*.py`, `tests/oracle/*.py`, `tests/properties/*.py`,
  `tests/security/*.py`, `scripts/*.py`.
- Method: line-by-line read of every core/io/cli module against the frozen
  spec (PROJECT_BOOK §9–§10, §12, §14); adversarial probe script
  (`/tmp/review_probe.py`, 10 cases, all re-run after the fix); grep for
  network/exec primitives in `src/`; oracle import-independence check;
  re-run of the full §12 gates after the fix.

## Verdict

**1 P1 found and fixed (R-01). 0 P0. 7 P3 notes, no action required.**
After the R-01 fix: 75 tests pass, ruff clean, mypy clean, repro self-test
60 cases / 0 failures, oracle parity 100% (60 cases + 6 presets), property
tests 1,000 cases pass.

## Findings

### R-01 (P1, FIXED) — `asof_select` used `available_at` instead of effective time in OBSERVED mode

- Path: `src/asoffence/core/visibility.py:203–234` (`asof_select`)
- Reproduction: two visible records, same (asset, field), OBSERVED mode.
  RA: `available_at` 10:00, `ingested_at` 10:05 (effective 10:05).
  RB: `available_at` 10:02, `ingested_at` 10:02 (effective 10:02).
  Before the fix `asof_select` returned RB; the effective-latest record is RA.
  Probe output before fix: `asof_select OBSERVED picks: RB (effective-latest is RA)`.
- Impact: the audit path (`audit_bundle` / `replay_decision`) never calls
  `asof_select`, so no verdict was affected; the helper is public API and
  the only caller in the tree was one PUBLIC-mode unit test (where
  `available_at == effective`, so the test passed either way). A downstream
  consumer using OBSERVED mode would have silently taken the wrong version.
- Fix: sort candidates by `effective_available_at(f, decision.visibility_mode)`
  (fallback epoch for `None`, which cannot occur for visible records) instead
  of `f.available_at`; docstring corrected to say EFFECTIVE time.
- Regression test: `tests/unit/test_replay.py::test_asof_select_observed_uses_effective_time`
  (the probe-5 scenario). Re-run after fix: probe returns RA; full suite 75 pass.

### R-02 (P3) — `validate.py` compares availability basis by string value

- Path: `src/asoffence/core/validate.py` (`proxy_count` / `unknown_count` use
  `f.availability_basis.value == "PROXY"` instead of enum identity).
  Works correctly (StrEnum values are exact); inconsistent with the enum
  comparisons used elsewhere. No change made.

### R-03 (P3) — `assert` in `Decision._tz_aware`

- Path: `src/asoffence/core/models.py` (`assert result is not None`).
  Asserts vanish under `python -O`, but `decision_time` is a required field
  so Pydantic rejects `None` before the validator runs. No change made.

### R-04 (P3) — report `run_id` is random

- Path: `src/asoffence/io/report_writer.py:build_report` (`uuid4`).
  Reports are not byte-reproducible run-to-run, but inputs are bound by
  SHA-256 hashes and the verdict is deterministic. Acceptable; no change.

### R-05 (P3) — `classify.py` imports `find_minimal_witness` only to re-export it

- Path: `src/asoffence/core/classify.py:30` / `__all__`. Ruff accepts it
  (name is in `__all__`). Harmless; no change.

### R-06 (P3) — `VisibleResolver` executemany fallback is ~85 s / 100k rows

- Path: `src/asoffence/core/visibility.py` (ImportError fallback).
  Only reachable if `pyarrow` cannot be imported; pyarrow is now a runtime
  dependency, so the fallback is nearly unreachable. Kept for correctness;
  no change.

### R-07 (P3, disclosed caveat) — review separation not satisfied

- See the separation caveat at the top of this file. The review pass itself
  is real (fresh checklists, adversarial probes, one genuine P1 found), but
  it is not an independent session/model.

### R-08 (P3) — BFS queue holds full path lists

- Path: `src/asoffence/core/graph.py:shortest_path_to_field`. O(V) memory per
  queued path; fine at the 100-node scale and bounded by the witness cache
  in `classify.py`. No change.

## Checks that passed (evidence)

Adversarial probe (`/tmp/review_probe.py`, 10 cases, re-run after R-01 fix):

| # | Case | Expected | Observed |
|---|---|---|---|
| 1 | Empty bundle | empty result, no crash | `summary` all 0, 0 decisions |
| 2 | Cyclic manifest F1↔F2 | ValueError | `feature DAG contains a cycle involving ['F1', 'F2']` |
| 3a | Inclusive boundary, eff == decision time | CLEAN | CLEAN |
| 3b | Strict boundary, eff == decision time | LEAK | LEAK |
| 4 | OBSERVED, missing `ingested_at` | INDETERMINATE / UNKNOWN_AVAILABILITY | INDETERMINATE, `['UNKNOWN_AVAILABILITY']` |
| 5 | `asof_select` OBSERVED ordering | RA (effective-latest) | RA after fix (RB before) |
| 6 | Duplicate `record_id` | validation error | `duplicate record_id(s): ['F1']` |
| 7 | Declared `cross_asset` with `universe_id` | CLEAN | CLEAN |
| 8 | Agent access, empty `record_ids` | INDETERMINATE / LINEAGE_INCOMPLETE | INDETERMINATE, `['LINEAGE_INCOMPLETE:AG1']` |
| 9 | Supersedes chain, revision not visible | LEAK / LATE_REVISION | LEAK, `['LATE_REVISION']` |
| 10 | Decision with no lineage rows | REPLAY_ONLY | REPLAY_ONLY |

Other checks:

- **Oracle independence:** `tests/oracle/oracle.py` imports only stdlib
  (`collections`, `datetime`); it imports nothing from `asoffence`.
  Parity: core == oracle on all 60 fixed cases + 6 presets (status, classes,
  witness paths) — `tests/oracle/test_parity.py`, re-run in the full suite.
- **Privacy boundary:** grep over `src/` for `socket|urllib|requests|httpx|
  subprocess|eval(|exec(|__import__|os.system` returns no hits (one false
  positive: the word "requests" inside a preset description string). No user
  Python is executed; lineage is declarative only; UI smoke binds 127.0.0.1.
- **Fail-closed spots verified by read + probe:** naive datetimes rejected
  (Pydantic `_require_tz`); EXACT/PROXY require `available_at`, UNKNOWN must
  not carry one; duplicate ids rejected; dangling parents/lineage refs
  rejected; cycles rejected; UNKNOWN never becomes CLEAN (P3 property tests
  + probe 4); no-lineage decisions are REPLAY_ONLY, never CLEAN (probe 10).
- **Precedence:** `classify.py` implements MISSING_LINEAGE >
  UNKNOWN_AVAILABILITY > CROSS_ENTITY > FUTURE_EVENT > LATE_REVISION >
  AVAILABILITY_AFTER_CUTOFF per row; status aggregation LEAK >
  INDETERMINATE > REPLAY_ONLY > CLEAN. Covered by the 60-case parity suite.
- **Known deviations (already disclosed, not review findings):**
  `find_minimal_witness` takes `(graph, feature_id, record_id, record_field)`
  instead of plan §5.2's `(graph, finding)`; CLI `--mode` accepts lowercase
  `public`/`observed` per frozen contract §5.4; benchmark target applies to
  the audit engine run (3.785 s), workload build reported separately.

## Coverage

| Area | Files reviewed | Result |
|---|---|---|
| Schemas / validation | `core/models.py`, `core/validate.py` | pass, R-02/R-03 notes |
| DAG / witness | `core/graph.py`, `core/witness.py` | pass, R-08 note |
| PIT / replay | `core/visibility.py`, `core/replay.py` | **R-01 fixed**, rest pass |
| Classification | `core/classify.py` | pass, R-05 note |
| CLI / reports | `cli.py`, `io/report_writer.py` | pass, R-04 note |
| I/O readers | `io/common.py`, `io/csv_reader.py`, `io/json_reader.py`, `io/lineage_reader.py`, `io/parquet_reader.py`, `io/loaders.py` | pass |
| Presets / UI | `data/presets.py`, `ui/app.py`, `ui/timeline.py`, `ui/dependency_graph.py` | pass (UI verified by 18 screenshots in T009) |
| Oracle / properties / security | `tests/oracle/*`, `tests/properties/*`, `tests/security/*` | pass |
| Scripts | `scripts/*.py` | pass, R-06 note |

## Re-verification after the R-01 fix (2026-12-10 ~01:46 UTC)

```
uv run ruff check src tests scripts   -> All checks passed!
uv run mypy src                       -> Success: no issues found in 24 source files
uv run pytest tests/ -q               -> 75 passed
uv run python scripts/repro_p045.py --self-test -> fixed cases: 60 (leaks=50, clean=10), failures: 0
```
