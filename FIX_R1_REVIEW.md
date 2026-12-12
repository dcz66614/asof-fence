# P045 AsOfFence — FIX-R1 independent review record

Reviewer: Codex gpt-6.3-astra (independent of the FIX-R1 implementer,
gpt-6.2-sol), three rounds, 2026-12-12. Round 1: FAIL (2 P1 / 4 P2 / 1 P3).
Round 2: FAIL (1 P1 / 3 P2 / 1 P3). Round 3 (below, verbatim): PASS.
All findings were fixed and regression-tested in
`tests/unit/test_fix_r1.py`; coordinator re-ran every gate personally
(see FINAL_QA.md FIX-R1 section).

---

# P045 AsOfFence FIX-R1 — Final verification

**Freeze:** `d110821` · **Code:** `b6d7663` · **Baseline:** `cf90928`

All five round-2 findings are closed. No new P0/P1 regressions were identified in the round-3 changes.

## Verification results

| Check | Result |
|---|---|
| Frozen test suite | PASS — 120/120 |
| Release checksums | PASS |
| Cutoff comparison parity | PASS — 16 cases |
| Live Streamlit smoke | PASS — HTTP 200 in 4.1 s |
| Unrelated-server rejection | PASS — exit 1 |
| Full benchmark | PASS — 6.935 s against 10 s target |
| Simulated benchmark overrun | PASS — exit 1 at 10.0001 s |
| Working tree | Clean |

The freeze commit changes only release documentation and checksums relative to `b6d7663`. Verification ran against a temporary export of the frozen commit. No repository files were edited.

## Round-3 regression review

- **Temporal classification:** UNKNOWN event-kind disclosure is additive. Confirmed availability and revision leaks retain `LEAK` precedence.
- **Graph caches:** Mapping proxies, frozen sets and defensive witness-path copies prevent mutation through the public accessors.
- **Smoke readiness:** The child must emit its selected address and remain alive. The occupied-port probe correctly rejected an unrelated server serving Streamlit-like content.
- **Benchmark enforcement:** The gate evaluates unrounded audit duration and returns nonzero on failure.
- **Agent attribution:** The first offending record is retained for record-specific mismatches.
- **Direct effective-time comparisons:** Both classifier and agent paths matched `is_eligible` across PUBLIC and OBSERVED modes, strict and inclusive cutoffs, and timestamp boundary cases.

## Round-2 disposition

| Finding | Severity | Disposition | Verification |
|---|---|---|---|
| P1-01 — UNKNOWN event kind suppresses temporal leak | P1 | **CLOSED** | Availability and late-revision regression probes passed, including oracle parity. |
| P2-01 — Mutable graph caches | P2 | **CLOSED** | Mapping and nested-set mutation rejected. Witness-path mutation did not persist. |
| P2-02 — Smoke gate accepts unrelated server | P2 | **CLOSED** | Live occupied-port probe rejected unrelated server. Normal startup passed. |
| P2-03 — Benchmark gate unenforced | P2 | **CLOSED** | Exact threshold passed. Simulated overrun failed. Full workload passed. |
| P3-01 — Agent mismatch reports wrong record ID | P3 | **CLOSED** | Multi-record regression correctly identified the offending record. |

**Open P0/P1 findings:** None identified.

**VERDICT: PASS**
