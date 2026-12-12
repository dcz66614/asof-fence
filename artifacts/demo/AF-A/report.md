# AsOfFence Audit Report — run-6cf1b6960b92

- Schema: `asoffence.report/1`
- Program version: 1.0.0
- Generated at: 2026-12-10T00:56:27Z (UTC)
- Overall status: **LEAK**

## Summary

- LEAK: 1
- CLEAN: 0
- INDETERMINATE: 0
- REPLAY_ONLY: 0

## Input hashes (SHA-256)

- `preset:AF-A`: `2e16f10bba38e689f45aa5a9e11c3aab14f893e17a18a1ce234aff85f08aed31`

## Decisions

### D-AAPL-2025-02-13 — LEAK

- Visible records at cutoff: 1
- **AVAILABILITY_AFTER_CUTOFF** record `F-AAPL-Q4-2024` feature `eps_ttm` — effective availability is not before the decision time
  - Witness: `eps_ttm → fundamentals.eps → F-AAPL-Q4-2024`
- **AVAILABILITY_AFTER_CUTOFF** record `F-AAPL-Q4-2024` feature `pe_ttm` — effective availability is not before the decision time
  - Witness: `pe_ttm → eps_ttm → fundamentals.eps → F-AAPL-Q4-2024`

## Limitations

Limitations: this report audits only the declared feature DAG and the actual lineage supplied. It cannot detect hidden dependencies, undeclared code paths, or model-internal pre-training memory. A CLEAN verdict means every audited actual dependency was verified against its available_at / ingested_at at the decision time; REPLAY_ONLY means no actual lineage was supplied and nothing about the real strategy is proven. PROXY timestamps are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN.
