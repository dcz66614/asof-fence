#!/usr/bin/env python3
"""Export the six presets to examples/AF-*/ as on-disk bundles (T007/T008).

facts.csv / decisions.csv / features.json / lineage.csv (+ agent_accesses.jsonl
when the preset has agent calls). Regenerating is deterministic: same input
produces byte-identical files.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from asoffence.data.presets import PRESET_SPECS, build_preset  # noqa: E402

FACT_FIELDS = [
    "record_id",
    "asset_id",
    "field",
    "value",
    "event_time",
    "period_start",
    "period_end",
    "available_at",
    "ingested_at",
    "availability_basis",
    "source_id",
    "revision_id",
    "supersedes_id",
    "unit",
    "currency",
]
DECISION_FIELDS = [
    "decision_id",
    "asset_id",
    "decision_time",
    "visibility_mode",
    "cutoff_policy",
    "universe_id",
]
LINEAGE_FIELDS = [
    "decision_id",
    "feature_id",
    "source_record_id",
    "consumer_asset_id",
    "dependency_role",
    "source_node_id",
]


def _write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})


def export_preset(preset_id: str) -> Path:
    bundle = build_preset(preset_id)
    out = REPO_ROOT / "examples" / preset_id
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(
        out / "facts.csv",
        FACT_FIELDS,
        [f.model_dump(mode="json") for f in bundle.facts],
    )
    _write_csv(
        out / "decisions.csv",
        DECISION_FIELDS,
        [d.model_dump(mode="json") for d in bundle.decisions],
    )
    (out / "features.json").write_text(
        bundle.manifest.model_dump_json(by_alias=True, indent=2), encoding="utf-8"
    )
    _write_csv(
        out / "lineage.csv",
        LINEAGE_FIELDS,
        [row.model_dump(mode="json") for row in bundle.lineage],
    )
    if bundle.agent_accesses:
        with (out / "agent_accesses.jsonl").open("w", encoding="utf-8") as fh:
            for acc in bundle.agent_accesses:
                fh.write(acc.model_dump_json() + "\n")
    return out


def main() -> int:
    for preset_id in sorted(PRESET_SPECS):
        print(f"{preset_id} -> {export_preset(preset_id)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
