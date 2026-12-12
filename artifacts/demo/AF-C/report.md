# AsOfFence Audit Report — run-e93458a1f956

- Schema: `asoffence.report/1`
- Program version: 1.0.0
- Generated at: 2026-12-10T00:56:29Z (UTC)
- Overall status: **LEAK**

## Summary

- LEAK: 1
- CLEAN: 0
- INDETERMINATE: 0
- REPLAY_ONLY: 0

## Input hashes (SHA-256)

- `preset:AF-C`: `a2b6cb248ebf2a943b776322eaec35c4c7adfaacbc1a997920fba2da7739faa2`

## Decisions

### D-AAPL-2025-02-13 — LEAK

- Visible records at cutoff: 2
- **CROSS_ENTITY** record `F-MSFT-Q4-2024` feature `eps_ttm` — same_asset feature consumed a record from another asset
  - Witness: `eps_ttm → fundamentals.eps → F-MSFT-Q4-2024`
- **CROSS_ENTITY** record `F-MSFT-Q4-2024` feature `pe_ttm` — same_asset feature consumed a record from another asset
  - Witness: `pe_ttm → eps_ttm → fundamentals.eps → F-MSFT-Q4-2024`

## Limitations

Limitations: this report audits only the declared feature DAG and the actual lineage supplied. It cannot detect hidden dependencies, undeclared code paths, or model-internal pre-training memory. A CLEAN verdict means every audited actual dependency was verified against its available_at / ingested_at at the decision time; REPLAY_ONLY means no actual lineage was supplied and nothing about the real strategy is proven. PROXY timestamps are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN.
