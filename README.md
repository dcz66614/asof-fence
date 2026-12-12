# AsOfFence (P045) — v1.0.0

Local point-in-time integrity auditor for quantitative research decisions.

Given `facts + decisions + feature_manifest + actual_lineage`, AsOfFence replays
the visible dataset at each decision time by `available_at`, classifies violations
(`LEAK` / `CLEAN` / `INDETERMINATE` / `REPLAY_ONLY`), and reports a BFS shortest
leak dependency path for every confirmed violation.

- Dual visibility modes: `PUBLIC` (uses `available_at`) and `OBSERVED`
  (uses `max(available_at, ingested_at)`).
- Default cutoff policy `strict_before`; `inclusive` only with explicit
  ordering evidence. `UNKNOWN` availability never becomes `CLEAN`.
- Only declarative dependencies and machine-readable lineage; never executes
  user Python. Local-first: Python 3.12 + DuckDB + Pydantic + Streamlit +
  Plotly. No network, no telemetry, no accounts.

## Install

```bash
uv sync --frozen --all-extras  # includes development and verification tools
uv run pytest tests/
```

Requires Python 3.12. No network access is needed after install. The tool
never makes outbound connections.

## Usage

```bash
# Audit a synthetic preset (AF-A..AF-F) and write report.json + report.md
uv run asoffence demo --preset AF-A --out artifacts/demo/AF-A

# Audit your own bundle (CSV / JSONL / Parquet facts; CSV / JSONL decisions)
uv run asoffence audit --facts facts.csv --decisions decisions.csv \
  --features features.json --lineage lineage.csv \
  --mode public --out out/

# Validate a bundle without auditing (exit 2 on any schema/referential error)
uv run asoffence validate --facts facts.csv --decisions decisions.csv \
  --features features.json --lineage lineage.csv

# Render an existing report.json as Markdown
uv run asoffence report out/report.json

# Interactive UI (localhost only)
uv run streamlit run src/asoffence/ui/app.py --server.address 127.0.0.1
# or open http://127.0.0.1:8501/?preset=AF-A&autorun=1
```

Exit codes: `0` = completed (a LEAK verdict is data, not a crash);
`1` = LEAK with `--fail-on-leak`, or an unexpected internal error;
`2` = input/validation error (bad file, bad schema, dangling reference).

Use `--universes universes.json` with `validate` or `audit` to supply
cross-asset universe member lists.

## Presets

| Preset | Scenario | Expected |
|---|---|---|
| AF-A | Earnings filed after the decision, used anyway | LEAK |
| AF-B | Future price bar referenced by a feature (event time after the decision) | LEAK |
| AF-C | Another ticker's fundamentals leak in (same_asset feature, other asset's record) | LEAK |
| AF-D | Late revision supersedes a visible version | LEAK |
| AF-E | Agent tool call returns data outside its window | LEAK |
| AF-F | All dependencies visible before the decision | CLEAN |

Each preset lives in `examples/AF-X/` with its own report in
`artifacts/demo/AF-X/` and UI screenshots (`ui_overview.png`,
`ui_timeline.png`, `ui_graph.png`).

## How it works

1. **Validate** — Pydantic schemas plus referential integrity (duplicate ids,
   dangling parents/lineage refs, cycles). Anything invalid fails closed.
2. **Replay** — for each decision, the visible set is the records whose
   effective availability is before the decision time (DuckDB for the set,
   sorted-times + bisect for bulk counts; the two agree on every case).
3. **Classify** — check lineage coverage, then classify rows in order of
   missing references, unknown availability, asset isolation, cross-asset
   universe checks, future event-time checks, late revisions, and late
   availability. Agent accesses have their own window and availability checks.
4. **Witness** — BFS shortest path from the feature through the DAG to the
   violating record (lexicographic tie-break, deterministic).
5. **Report** — `asoffence.report/1` JSON + Markdown with input SHA-256
   hashes, per-decision and per-feature results, and the limitations statement.

## Verification (SPEC 1.0.0 §12)

- 60 fixed cases: 50 planted leaks all detected, 10 clean with zero false
  positives (`uv run python scripts/repro_p045.py --self-test`).
- Independent oracle (pure stdlib, imports nothing from `asoffence`) agrees
  with the core on all 60 cases + 6 presets — 100% parity.
- 1,000 fixed-seed property tests (seed `20261210`): shuffle-invariance,
  cross-asset isolation, UNKNOWN-never-CLEAN, random oracle parity.
- Performance: 100,000 facts / 2,000 decisions / 100 nodes / 500,000 lineage
  edges audits in **8.520 s** (target ≤ 10 s; measured 2026-12-12 on a
  contended shared VM — the same code measured 5.124–5.830 s in quieter
  runs the same day; see `artifacts/benchmark/benchmark.json`).
- Security: 5 tests (socket-disabled audit, no network clients in `src/`,
  oversized-file rejection, formula values stored as inert text, localhost-only
  UI). See `CODE_REVIEW.md` for the T013 review (1 P1 found and fixed).

## Docs

- `docs/DATA_SCHEMA.md` — frozen input/output contracts.
- `docs/LIMITATIONS.md` — what this tool cannot detect.
- `docs/OPERATIONS.md` — running, updating, and troubleshooting.
- `docs/adr/` — architecture decision records (ADR-001 record-level
  `event_time_kind`; ADR-002 dev-dependency command errata).
- [Competition](docs/COMPETITION.md) — related tools and capability comparison.
- `CODE_REVIEW.md` — T013 review findings and re-verification.
- `THIRD_PARTY_NOTICES.md` — dependency licenses (53 packages, 0 unknown).
- `ENVIRONMENT.md` — the exact environment the release was built and
  verified on.

License: MIT (`LICENSE`).
