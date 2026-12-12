"""Unit tests for I/O readers (T008) and CLI/report (T007)."""

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from asoffence.cli import main as cli_main
from asoffence.core.replay import audit_bundle
from asoffence.data.presets import build_preset
from asoffence.io.loaders import load_bundle
from asoffence.io.report_writer import build_report, write_report


def _write_example(tmp_path: Path, preset_id: str = "AF-F") -> dict[str, Path]:
    import csv

    bundle = build_preset(preset_id)
    facts_path = tmp_path / "facts.csv"
    with facts_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["record_id", "asset_id", "field", "value", "available_at",
                        "ingested_at", "availability_basis", "source_id", "revision_id"],
        )
        writer.writeheader()
        for f in bundle.facts:
            writer.writerow(
                {
                    "record_id": f.record_id,
                    "asset_id": f.asset_id,
                    "field": f.field,
                    "value": f.value,
                    "available_at": f.available_at.isoformat().replace("+00:00", "Z")
                    if f.available_at
                    else "",
                    "ingested_at": f.ingested_at.isoformat().replace("+00:00", "Z")
                    if f.ingested_at
                    else "",
                    "availability_basis": f.availability_basis.value,
                    "source_id": f.source_id,
                    "revision_id": f.revision_id,
                }
            )
    dec_path = tmp_path / "decisions.csv"
    with dec_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["decision_id", "asset_id", "decision_time", "visibility_mode",
                        "cutoff_policy"],
        )
        writer.writeheader()
        for d in bundle.decisions:
            writer.writerow(
                {
                    "decision_id": d.decision_id,
                    "asset_id": d.asset_id,
                    "decision_time": d.decision_time.isoformat().replace("+00:00", "Z"),
                    "visibility_mode": d.visibility_mode.value,
                    "cutoff_policy": d.cutoff_policy.value,
                }
            )
    feat_path = tmp_path / "features.json"
    feat_path.write_text(bundle.manifest.model_dump_json(by_alias=True), encoding="utf-8")
    lin_path = tmp_path / "lineage.csv"
    with lin_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["decision_id", "feature_id", "source_record_id",
                        "consumer_asset_id", "dependency_role", "source_node_id"],
        )
        writer.writeheader()
        for row in bundle.lineage:
            writer.writerow(row.model_dump(mode="json"))
    return {
        "facts": facts_path,
        "decisions": dec_path,
        "features": feat_path,
        "lineage": lin_path,
    }


def test_csv_roundtrip_matches_preset(tmp_path):
    paths = _write_example(tmp_path, "AF-F")
    bundle = load_bundle(paths["facts"], paths["decisions"], paths["features"], paths["lineage"])
    assert audit_bundle(bundle).decisions[0].status == "CLEAN"


def test_csv_and_jsonl_facts_agree(tmp_path):
    paths = _write_example(tmp_path, "AF-A")
    bundle_csv = load_bundle(
        paths["facts"], paths["decisions"], paths["features"], paths["lineage"]
    )
    jsonl_path = tmp_path / "facts.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for fact in bundle_csv.facts:
            fh.write(fact.model_dump_json() + "\n")
    bundle_jsonl = load_bundle(
        jsonl_path, paths["decisions"], paths["features"], paths["lineage"]
    )
    assert [f.record_id for f in bundle_jsonl.facts] == [
        f.record_id for f in bundle_csv.facts
    ]
    assert audit_bundle(bundle_jsonl).decisions[0].status == "LEAK"


def test_parquet_facts_agree(tmp_path):
    bundle = build_preset("AF-F")
    table = pa.table(
        {
            "record_id": [f.record_id for f in bundle.facts],
            "asset_id": [f.asset_id for f in bundle.facts],
            "field": [f.field for f in bundle.facts],
            "value": [f.value for f in bundle.facts],
            "available_at": [f.available_at for f in bundle.facts],
            "ingested_at": [f.ingested_at for f in bundle.facts],
            "availability_basis": [f.availability_basis.value for f in bundle.facts],
            "source_id": [f.source_id for f in bundle.facts],
            "revision_id": [f.revision_id for f in bundle.facts],
        }
    )
    pq_path = tmp_path / "facts.parquet"
    pq.write_table(table, pq_path)
    paths = _write_example(tmp_path, "AF-F")
    loaded = load_bundle(pq_path, paths["decisions"], paths["features"], paths["lineage"])
    assert audit_bundle(loaded).decisions[0].status == "CLEAN"


def test_bad_csv_rejected(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("record_id,asset_id\nX,Y\n", encoding="utf-8")
    paths = _write_example(tmp_path, "AF-F")
    with pytest.raises(ValueError):
        load_bundle(bad, paths["decisions"], paths["features"], paths["lineage"])


def test_remote_path_rejected(tmp_path):
    paths = _write_example(tmp_path, "AF-F")
    with pytest.raises(ValueError, match="remote"):
        load_bundle(
            "https://example.com/facts.csv",
            paths["decisions"],
            paths["features"],
            paths["lineage"],
        )


def test_cli_validate_ok(tmp_path, capsys):
    paths = _write_example(tmp_path, "AF-F")
    code = cli_main(
        [
            "validate",
            "--facts",
            str(paths["facts"]),
            "--decisions",
            str(paths["decisions"]),
            "--features",
            str(paths["features"]),
            "--lineage",
            str(paths["lineage"]),
        ]
    )
    assert code == 0
    assert "valid:" in capsys.readouterr().out


def test_cli_validate_bad(tmp_path):
    paths = _write_example(tmp_path, "AF-F")
    code = cli_main(
        [
            "validate",
            "--facts",
            str(paths["facts"]),
            "--decisions",
            str(paths["decisions"]),
            "--features",
            str(paths["features"]),
            "--lineage",
            str(tmp_path / "missing.csv"),
        ]
    )
    assert code == 2


def test_cli_demo_all_presets(tmp_path):
    from asoffence.data.presets import preset_expected_status

    for preset_id in ["AF-A", "AF-B", "AF-C", "AF-D", "AF-E", "AF-F"]:
        out = tmp_path / preset_id
        code = cli_main(["demo", "--preset", preset_id, "--out", str(out)])
        assert code == 0, preset_id
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        assert report["status"] == preset_expected_status(preset_id), preset_id
        assert (out / "report.md").exists()


def test_cli_audit_writes_hashed_report(tmp_path):
    paths = _write_example(tmp_path, "AF-A")
    out = tmp_path / "out"
    code = cli_main(
        [
            "audit",
            "--facts",
            str(paths["facts"]),
            "--decisions",
            str(paths["decisions"]),
            "--features",
            str(paths["features"]),
            "--lineage",
            str(paths["lineage"]),
            "--mode",
            "public",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["schema"] == "asoffence.report/1"
    assert report["status"] == "LEAK"
    assert len(report["input_hashes"]["facts"]) == 64
    assert "LIMITATIONS" not in report["limitations"]
    assert "cannot detect hidden dependencies" in report["limitations"]


def test_report_markdown_contains_witness(tmp_path):
    bundle = build_preset("AF-A")
    report = build_report(audit_bundle(bundle), {"preset:AF-A": "0" * 64}, {"mode": "PUBLIC"})
    json_path, md_path = write_report(report, tmp_path)
    text = md_path.read_text(encoding="utf-8")
    assert "pe_ttm → eps_ttm → fundamentals.eps → F-AAPL-Q4-2024" in text
    assert json_path.exists()
