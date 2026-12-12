# AsOfFence Audit Report — run-e6541356271c

- Schema: `asoffence.report/1`
- Program version: 1.0.0
- Generated at: 2026-12-10T00:56:28Z (UTC)
- Overall status: **LEAK**

## Summary

- LEAK: 1
- CLEAN: 0
- INDETERMINATE: 0
- REPLAY_ONLY: 0

## Input hashes (SHA-256)

- `preset:AF-B`: `6496222a5ca419be01577f6ee3b99ed7cbd6a8ee53b0b00d3ca3a5e940190cd3`

## Decisions

### D-AAPL-2025-02-13 — LEAK

- Visible records at cutoff: 2
- **FUTURE_EVENT** record `F-AAPL-CLOSE-AF` feature `pe_ttm` — event_time is after the decision time
  - Witness: `pe_ttm → market.close → F-AAPL-CLOSE-AF`

## Limitations

Limitations: this report audits only the declared feature DAG and the actual lineage supplied. It cannot detect hidden dependencies, undeclared code paths, or model-internal pre-training memory. A CLEAN verdict means every audited actual dependency was verified against its available_at / ingested_at at the decision time; REPLAY_ONLY means no actual lineage was supplied and nothing about the real strategy is proven. PROXY timestamps are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN.
