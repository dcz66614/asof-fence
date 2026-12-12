# AsOfFence Audit Report — run-8ac573623211

- Schema: `asoffence.report/1`
- Program version: 1.0.0
- Generated at: 2026-12-10T00:56:31Z (UTC)
- Overall status: **CLEAN**

## Summary

- LEAK: 0
- CLEAN: 1
- INDETERMINATE: 0
- REPLAY_ONLY: 0

## Input hashes (SHA-256)

- `preset:AF-F`: `0c8352eb9871c0e77eef7322ca73efd9161ba14fe30d83b5a46a68a59cd2522c`

## Decisions

### D-AAPL-2025-02-13 — CLEAN

- Visible records at cutoff: 2

## Limitations

Limitations: this report audits only the declared feature DAG and the actual lineage supplied. It cannot detect hidden dependencies, undeclared code paths, or model-internal pre-training memory. A CLEAN verdict means every audited actual dependency was verified against its available_at / ingested_at at the decision time; REPLAY_ONLY means no actual lineage was supplied and nothing about the real strategy is proven. PROXY timestamps are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN.
