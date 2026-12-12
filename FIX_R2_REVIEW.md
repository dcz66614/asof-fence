# P045 AsOfFence — FIX-R2 independent review record

Reviewer: Codex gpt-6.3-astra (independent of the FIX-R2 implementer),
25 rounds, 2026-12-12. GPT final review R2 returned FAIL (0 P0 / 1 P1 /
5 P2); FIX-R2 closed all six findings (concrete source-node lineage
binding with an independent oracle, UNKNOWN-availability disclosure of
established asset violations, README preset mapping, record-level
event_time_kind ADR, release commit labelling). The Astra review then
ran 25 rounds against successive FIX-R2 commits; every round's
findings were fixed and regression-tested in
`tests/unit/test_fix_r2.py` (153 tests, each with fail-before evidence
in `artifacts/qa/fix_r2*_fail_before.log`), and the coordinator
re-ran every gate personally after each round (see FINAL_QA.md
FIX-R2 section).

Round history (verdict per round):

| Round | Verdict |
|---|---|
| 1 | FAIL (3 P1 / 2 P2) |
| 2 | FAIL (1 P1 / 1 P2) |
| 3 | FAIL (4 P1) |
| 4 | FAIL (5 P1 / 1 P2) |
| 5 | FAIL (2 P1) |
| 6 | FAIL (2 P1 / 3 P2 / 1 P3) |
| 7 | FAIL (6 P1 / 4 P2) |
| 8 | FAIL (5 P1 / 1 P2) |
| 9 | FAIL (2 P1 / 3 P2) |
| 10 | FAIL (2 P1 / 1 P2 / 1 P3) |
| 11 | FAIL (2 P1 / 2 P2 / 2 P3) |
| 12 | FAIL (1 P1 / 3 P2 / 2 P3) |
| 13 | FAIL (2 P1 / 2 P2 / 3 P3) |
| 14 | FAIL (1 P1 / 2 P2 / 2 P3) |
| 15 | FAIL (3 P1 / 3 P2) |
| 16 | FAIL (3 P1 / 1 P2) |
| 17 | FAIL (2 P1 / 1 P2) |
| 18 | FAIL (2 P1 / 3 P2) |
| 19 | FAIL (2 P1 / 4 P2) |
| 20 | FAIL (2 P1 / 3 P2) |
| 21 | FAIL (0 P1 / 3 P2 / 1 P3) |
| 22 | FAIL (1 P1 / 3 P2) |
| 23 | FAIL (1 P1 / 1 P2) |
| 24 | FAIL (1 P1 / 2 P2) |
| 25 | PASS (0 / 0 / 0 / 0) |

Recurring themes across rounds: audit-boundary revalidation against
in-place mutation, retained assignment values, subclass and
container-type escapes; input-integrity contracts (CSV/JSONL/Parquet
strictness, timestamp grammar parity between core and oracle);
oracle raw-input validation completeness; report-consumer integrity
(Markdown escaping, status/summary/witness reconciliation); UI
stale-state and error handling. The final round's verdict follows
verbatim.

---

VERDICT: PASS (P0: 0 / P1: 0 / P2: 0 / P3: 0)

## Round 25 independent review

Reviewed commit `232b554d82ccce14b896efbc5d4fa540c151817c`. No new release-blocking or lower-severity defects were reproduced.

### 1. Test suite

| Command | Result |
|---|---|
| `git diff 6377b2f..232b554 -- src tests` | Reviewed implementation and regression tests |
| `.venv/bin/python -m pytest -q` | **276 passed in 22.28s** |
| `.venv/bin/python -m pytest -q -k review24` | 3 passed, 273 deselected |
| `git status --short` | Clean |

Disabled bytecode generation and pytest caching to preserve the repository.

### 2. Round-24 closure verification

| Finding | Independent result |
|---|---|
| R24 P1-01 — undefined sentinel | **CLOSED** |
| R24 P2-01 — raw manifest schema sentinel | **CLOSED** |
| R24 P2-02 — damaged instance metadata | **CLOSED** |

Verified the shared validation in `src/asoffence/core/models.py:31-56` and independent reconstruction in `src/asoffence/core/validate.py:253-267`.

Additional local Python probes produced the following results.

| Probe | Result |
|---|---|
| Sentinel inside feature parents | Rejected |
| Sentinel inside universe members | Rejected |
| Sentinel inside agent record IDs | Rejected |
| Direct `object.__setattr__` mutation | Rejected during audit |
| `model_copy(update=...)` containing sentinel | Rejected during audit |
| Subclass overriding assignment with `object.__setattr__` | Rejected during audit |
| Subclass using Pydantic's base assignment implementation | Rejected during assignment |
| Damaged private, extra and fields-set metadata | Normalization and audit completed |
| Deleted private, extra and fields-set metadata | Correct CLEAN and INDETERMINATE outcomes preserved |

The oracle independently rejected all three nested sentinel cases.

### 3. Classification and oracle parity

Ran additional in-memory Python tests using the existing `_raw_bundle_dict` fixture, `core_audit`, and `oracle_audit`. Compared raw dictionaries and JSON-round-tripped bundles, including decision IDs, statuses, summary counts, reasons, violation classes, record IDs, feature IDs and witness paths.

| Scenario | Result |
|---|---|
| Explicit binding in one decision, inferred binding to another node in a different decision | Both CLEAN with complete evidence |
| Contradictory explicit and inferred bindings within one decision | INDETERMINATE |
| Demoted rows providing the only evidence for two features | Both missing branches reported |
| Unaffected second decision sharing the record | CLEAN |
| UNKNOWN-basis record with future observation | INDETERMINATE, bound witness preserved |
| UNKNOWN-basis agent return under OBSERVED | Never CLEAN |
| Equal-length cross-asset witness paths | Deterministic lexicographic selection |

**Temporal matrix:** 108 scenarios covering availability basis, event kind, visibility mode, ingestion timing and agent participation. All agreed between core and oracle on both input representations.

**Witness determinism:** Reversing the declaration and parent ordering retained the same shortest witness:

```text
f → b → a.eps → EA
```

**Demotion coverage:** The contradictory decision produced both expected missing-branch reasons:

```text
MISSING_LINEAGE:f:a.eps
MISSING_LINEAGE:g:b.eps
```

Both contradictory rows also produced `LINEAGE_SOURCE_UNRESOLVED`.

### 4. Findings

None.

One semantic detail merits recording. `src/asoffence/core/classify.py:407-418` and `:682-684` stop temporal classification when availability is UNKNOWN. The oracle follows the same rule. Consequently, a future observation with UNKNOWN availability remains INDETERMINATE. This is consistent with the temporal gating documented in `docs/DATA_SCHEMA.md:123-127`, so I did not classify it as a defect.

### 5. Confidence

**High for the requested review scope.** All 276 repository tests passed, including the prior regression suite. The round-24 fixes held under the additional mutation and reconstruction probes, and the classification comparisons exposed no false-CLEAN, wrong-witness or valid-input parity defect.

Earlier-round closures were confirmed through their retained regression tests, without independently reconstructing every historical reproduction from scratch.

No repository files were modified.
