# AsOfFence Audit Report — run-11a748521a8f

- Schema: `asoffence.report/1`
- Program version: 1.0.0
- Generated at: 2026-12-10T00:56:31Z (UTC)
- Overall status: **LEAK**

## Summary

- LEAK: 1
- CLEAN: 0
- INDETERMINATE: 0
- REPLAY_ONLY: 0

## Input hashes (SHA-256)

- `preset:AF-E`: `8eb229c745bcf067bdb16e9707405ce77daf3876bc0547132d64117e660b1be1`

## Decisions

### D-AAPL-2025-02-13 — LEAK

- Visible records at cutoff: 2
- **AGENT_WINDOW_MISMATCH** record `F-AAPL-Q4-2024` feature `None` — agent access crosses the decision time

## Limitations

Limitations: this report audits only the declared feature DAG and the actual lineage supplied. It cannot detect hidden dependencies, undeclared code paths, or model-internal pre-training memory. A CLEAN verdict means every audited actual dependency was verified against its available_at / ingested_at at the decision time; REPLAY_ONLY means no actual lineage was supplied and nothing about the real strategy is proven. PROXY timestamps are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN.
