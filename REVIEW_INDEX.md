# P045 AsOfFence — Review Index

- Generated: 2026-12-12T16:28:49Z
- Code commit: `232b554d82ccce14b896efbc5d4fa540c151817c` (last commit touching src/tests/scripts/docs/examples; the review pack embeds this commit's tree byte-identically)
- Review-pack generation commit (HEAD at generation): `e50ea9cc58deb8aeb8496af350ca18b6ef2956d0`
- Freeze commit: the commit containing this index — recorded in `FREEZE.md` (coordinator dir) and the review brief. See `RELEASE_MANIFEST.json` `commits`.

## Review packs

| Pack | Contents |
|---|---|
| `REVIEW_PACK_01.md` (8561fc6372d5…) | All 24 source files under `src/asoffence/`, verbatim, each with SHA-256 |

## Review records

| Document | Contents |
|---|---|
| `CODE_REVIEW.md` | Builder T013 review (same session) — findings (1 P1 fixed, 0 P0, 7 P3 notes), adversarial probe evidence, re-verification |
| `INDEPENDENT_REVIEW_T013.md` | Independent T013 review (fresh session) — GO-WITH-FIXES: 1 P1, 2 P2s, 3 P3s; all six fixed in FIX-T013 |
| `REVIEW_PACK_01.md` | Frozen source, verbatim, per-file SHA-256 |
| `RELEASE_MANIFEST.json` | Freeze identity: labeled commits (code / review-pack / freeze), gate numbers |
| `FREEZE.md` (coordinator dir) | Freeze record (all three commit hashes + zip SHA-256) and clean-copy verification |
| `GPT_FINAL_REVIEW_R1.md` (coordinator dir) | GPT R1 verdict: FAIL (0 P0 / 3 P1 / 6 P2), verified against the live conversation |
| `GPT_FINAL_REVIEW_R2.md` (coordinator dir) | GPT R2 verdict: FAIL (0 P0 / 1 P1 / 5 P2) — P1-R2-01 source-node binding, P2-R2-01..05 |
| `FIX_R1_REVIEW.md` | Independent Astra review of FIX-R1 (round 3 PASS) |
| `FIX_R2_REVIEW.md` | Independent Astra review of FIX-R2 |
| `docs/adr/ADR-001-event-time-kind-record-level.md` | Record-level `event_time_kind` contract (P2-R2-03) |
| `docs/adr/ADR-002-dev-dependency-command-errata.md` | `uv sync --frozen --all-extras` errata for the frozen plan (P2-R2-04) |
| `FINAL_QA.md` | Gate records: T015, FIX-T013, FIX-R1, FIX-R2 (276 tests, raw logs in `artifacts/qa/`) |
| `DAY1_GATE.md` | Day-1 gate record |
| `docs/COMPETITION.md` | Neighbour analysis (AhaSignals PIT Input Checker as top neighbour) |

## Source files in the pack

- `src/asoffence/__init__.py` — SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`
- `src/asoffence/cli.py` — SHA-256 `459c5a82cacf41ab484748854068920dbf81edb71dd0274193bdf5d9a5c1b111`
- `src/asoffence/core/__init__.py` — SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`
- `src/asoffence/core/classify.py` — SHA-256 `f2bf1324ac7aca2acac3ec07745f078f8930f3e6a12de7b8b335718dd00143e4`
- `src/asoffence/core/graph.py` — SHA-256 `64b75f369c092384f591a1c53c81f7f03f747d04783ff20618bf7494a51f7d7a`
- `src/asoffence/core/models.py` — SHA-256 `31863b5c55acf6271bbc394b6f61c7433598a5567f668f5b396656ed0324bba0`
- `src/asoffence/core/replay.py` — SHA-256 `51529ff3695d7613c1dec685b428a74864246bb5c026a1db27cf5b0937926ab7`
- `src/asoffence/core/validate.py` — SHA-256 `68d82cd4ac2a22033c5d557b16b90bf6f51d80ce70386dc0fc68646b45f51efa`
- `src/asoffence/core/visibility.py` — SHA-256 `82c79ec0c25bd7940cb02227fe6e22383b403e33159643500af57fe77a2b93bf`
- `src/asoffence/core/witness.py` — SHA-256 `66e78b1babe13c47660e8c9f0638b4c119cf1f2efca645e0ac6beab55a67c3dc`
- `src/asoffence/data/__init__.py` — SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`
- `src/asoffence/data/presets.py` — SHA-256 `5ae744e8ad0a6ff695540601fc546e61a1fe5e7a5799d082361c5c113662b9c9`
- `src/asoffence/io/__init__.py` — SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`
- `src/asoffence/io/common.py` — SHA-256 `5fd546b04f83820d437998be74f26db4683e1c49d471d82b8f9cb2baa0a14d6a`
- `src/asoffence/io/csv_reader.py` — SHA-256 `7643cfc647c2b8b1dff5f73f10167796ec5f68d14580b1605fc6e0ad71c1ee0f`
- `src/asoffence/io/json_reader.py` — SHA-256 `4887a504ab915bd8553f44958a2abcf22c9576320b2f8572fb99ea4a405439e7`
- `src/asoffence/io/lineage_reader.py` — SHA-256 `0e19cc8de66d05aaad7f121f3397b1affadd80864dae70723b1bf11ed5e74e64`
- `src/asoffence/io/loaders.py` — SHA-256 `eb61d11c60cbeb93f32ae01d5e6ed1d1f566cf70429de51c7689f9ee6ef19ca7`
- `src/asoffence/io/parquet_reader.py` — SHA-256 `49a87a6eac2a2ec53b1581b27d1ab24930391fbb06f39f09e30878d16c435194`
- `src/asoffence/io/report_writer.py` — SHA-256 `235a04000940705e6d1249487fcd13545c4d049d414b78ae2f6b35d4b1d6f6b1`
- `src/asoffence/ui/__init__.py` — SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`
- `src/asoffence/ui/app.py` — SHA-256 `30830d1d11f7cb3281a554b9201d8a4045f669dee0f4461f77ae6ea46b189d77`
- `src/asoffence/ui/dependency_graph.py` — SHA-256 `5ec989af7442ad24ccd3402f9f1d3e2c73ee6bb654244c733087ee73c61c7c5b`
- `src/asoffence/ui/timeline.py` — SHA-256 `fda533ba95f4d4c34d4ce6f801490bf3463fe92c58916d1b7b33a67ac661f2e9`
