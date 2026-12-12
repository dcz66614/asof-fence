# AsOfFence Audit Report — run-59f2cc4f4089

- Schema: `asoffence.report/1`
- Program version: 1.0.0
- Generated at: 2026-12-10T00:56:32Z (UTC)
- Overall status: **LEAK**

## Summary

- LEAK: 1
- CLEAN: 0
- INDETERMINATE: 0
- REPLAY_ONLY: 0

## Input hashes (SHA-256)

- `decisions`: `de8ab49cc8093915623cc2893c1444128c72610cb9f120f702f2ae009b68b886`
- `facts`: `bb66d2c20e0df73cc035ed36e0dde4bccf47be12651e2067c0a30531194d6536`
- `features`: `6b9117e9ee14529f434f8efbc3c638f8d8d3969985e68773b9de6683c30799cc`
- `lineage`: `6b002dde40bdb1f12b1c7562d243ecc5e992ffb1c5058a7fb25000c4d1af5db3`

## Decisions

### D-AAPL-2025-02-13 — LEAK

- Visible records at cutoff: 1
- **AVAILABILITY_AFTER_CUTOFF** record `F-AAPL-Q4-2024` feature `eps_ttm` — effective availability is not before the decision time
  - Witness: `eps_ttm → fundamentals.eps → F-AAPL-Q4-2024`
- **AVAILABILITY_AFTER_CUTOFF** record `F-AAPL-Q4-2024` feature `pe_ttm` — effective availability is not before the decision time
  - Witness: `pe_ttm → eps_ttm → fundamentals.eps → F-AAPL-Q4-2024`

## Limitations

Limitations: this report audits only the declared feature DAG and the actual lineage supplied. It cannot detect hidden dependencies, undeclared code paths, or model-internal pre-training memory. A CLEAN verdict means every audited actual dependency was verified against its available_at / ingested_at at the decision time; REPLAY_ONLY means no actual lineage was supplied and nothing about the real strategy is proven. PROXY timestamps are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN.
