"""End-to-end integration tests (T010): files -> CLI -> report -> UI figures."""

import json
from pathlib import Path

from asoffence.cli import main as cli_main
from asoffence.core.replay import audit_bundle
from asoffence.data.presets import (
    PRESET_SPECS,
    build_preset,
    preset_expected_classes,
    preset_expected_status,
)
from asoffence.io.loaders import load_bundle
from asoffence.ui.dependency_graph import build_dependency_figure
from asoffence.ui.timeline import build_timeline_figure

REPO_ROOT = Path(__file__).resolve().parents[2]


def _example_paths(preset_id: str) -> dict[str, Path]:
    base = REPO_ROOT / "examples" / preset_id
    paths = {
        "facts": base / "facts.csv",
        "decisions": base / "decisions.csv",
        "features": base / "features.json",
        "lineage": base / "lineage.csv",
    }
    accesses = base / "agent_accesses.jsonl"
    if accesses.exists():
        paths["accesses"] = accesses
    return paths


def test_all_presets_e2e_from_files():
    for preset_id in sorted(PRESET_SPECS):
        paths = _example_paths(preset_id)
        bundle = load_bundle(
            paths["facts"],
            paths["decisions"],
            paths["features"],
            paths["lineage"],
            paths.get("accesses"),
        )
        result = audit_bundle(bundle)
        assert len(result.decisions) == 1, preset_id
        dec = result.decisions[0]
        assert dec.status == preset_expected_status(preset_id), preset_id
        got = sorted({f.violation_class for f in dec.findings})
        assert got == preset_expected_classes(preset_id), preset_id


def test_file_bundle_matches_in_memory_preset():
    for preset_id in sorted(PRESET_SPECS):
        paths = _example_paths(preset_id)
        file_bundle = load_bundle(
            paths["facts"],
            paths["decisions"],
            paths["features"],
            paths["lineage"],
            paths.get("accesses"),
        )
        mem_bundle = build_preset(preset_id)
        assert file_bundle.model_dump_json() == mem_bundle.model_dump_json(), preset_id


def test_cli_audit_all_presets_from_files(tmp_path):
    for preset_id in sorted(PRESET_SPECS):
        paths = _example_paths(preset_id)
        out = tmp_path / preset_id
        argv = [
            "audit",
            "--facts", str(paths["facts"]),
            "--decisions", str(paths["decisions"]),
            "--features", str(paths["features"]),
            "--lineage", str(paths["lineage"]),
            "--mode", "public",
            "--out", str(out),
        ]
        if "accesses" in paths:
            argv += ["--accesses", str(paths["accesses"])]
        code = cli_main(argv)
        assert code == 0, preset_id
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        assert report["status"] == preset_expected_status(preset_id), preset_id
        assert (out / "report.md").exists()
        # every input hash is a 64-hex SHA-256
        for digest in report["input_hashes"].values():
            assert len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)


def test_cli_audit_observed_mode_still_leaks(tmp_path):
    paths = _example_paths("AF-A")
    out = tmp_path / "obs"
    code = cli_main(
        [
            "audit",
            "--facts", str(paths["facts"]),
            "--decisions", str(paths["decisions"]),
            "--features", str(paths["features"]),
            "--lineage", str(paths["lineage"]),
            "--mode", "observed",
            "--out", str(out),
        ]
    )
    assert code == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["status"] == "LEAK"


def test_ui_figures_render_for_all_presets():
    for preset_id in sorted(PRESET_SPECS):
        bundle = build_preset(preset_id)
        fig_t = build_timeline_figure(bundle, bundle.decisions[0])
        assert fig_t.data, preset_id
        from asoffence.core.graph import build_feature_graph

        fig_g = build_dependency_figure(build_feature_graph(bundle.manifest))
        assert fig_g.data, preset_id
