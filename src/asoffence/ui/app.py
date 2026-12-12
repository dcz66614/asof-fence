"""AsOfFence Streamlit UI (T009).

Local only: run with ``uv run streamlit run src/asoffence/ui/app.py
--server.address 127.0.0.1``. No network, no telemetry, no upload of user
data anywhere. Pick a preset or upload local files, choose the visibility
mode, run the audit, inspect the timeline / DAG / witness, export JSON+Markdown.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st

from asoffence.core.graph import build_feature_graph
from asoffence.core.models import Bundle, VisibilityMode
from asoffence.core.replay import BundleResult, audit_bundle
from asoffence.data.presets import PRESET_DESCRIPTIONS, build_preset
from asoffence.io.loaders import load_bundle
from asoffence.io.report_writer import build_report, report_to_markdown, sha256_text
from asoffence.ui.dependency_graph import build_dependency_figure
from asoffence.ui.timeline import build_timeline_figure

PRESETS = sorted(PRESET_DESCRIPTIONS)


def load_uploaded_bundle(uploads: dict[str, Any]) -> Bundle:
    """Load a bundle from local upload copies and remove the copies after use."""
    paths: dict[str, Path] = {}
    try:
        for key in ("facts", "decisions", "features", "lineage", "accesses"):
            uploaded = uploads.get(key)
            if uploaded is None:
                if key in ("facts", "decisions", "features"):
                    raise ValueError(f"missing required upload: {key}")
                continue
            suffix = Path(uploaded.name).suffix
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                paths[key] = Path(tmp.name)
                tmp.write(uploaded.getvalue())
        return load_bundle(
            paths["facts"], paths["decisions"], paths["features"],
            paths.get("lineage"), paths.get("accesses"),
        )
    finally:
        for path in paths.values():
            path.unlink(missing_ok=True)


def _audit(bundle: Bundle, mode: str) -> tuple[BundleResult, dict]:
    if mode != "KEEP":
        wanted = VisibilityMode(mode)
        for decision in bundle.decisions:
            decision.visibility_mode = wanted
    result = audit_bundle(bundle)
    report = build_report(
        result,
        {"bundle": sha256_text(bundle.model_dump_json())},
        {"mode": mode, "program_version": "1.0.0"},
    )
    return result, report


def main() -> None:
    st.set_page_config(page_title="AsOfFence — point-in-time auditor", layout="wide")
    st.title("AsOfFence — point-in-time integrity auditor")
    st.caption(
        "Replays the visible dataset at each decision time by available_at. "
        "UNKNOWN never becomes CLEAN. Local only — no data leaves this machine."
    )

    col_a, col_b, col_c = st.columns(3)
    params = st.query_params
    preset_default = params.get("preset", PRESETS[0])
    if preset_default not in PRESETS:
        preset_default = PRESETS[0]
    with col_a:
        source = st.selectbox("Input source", ["Preset"] + ["Upload files"])
    with col_b:
        preset = st.selectbox(
            "Preset", PRESETS, index=PRESETS.index(preset_default),
            disabled=source != "Preset",
        )
    with col_c:
        mode = st.selectbox("Visibility mode", ["KEEP", "PUBLIC", "OBSERVED"])

    bundle: Bundle | None = None
    if source == "Preset":
        st.info(PRESET_DESCRIPTIONS[preset])
        try:
            bundle = build_preset(preset)
        except (ValueError, OSError) as exc:
            for key in ("result", "report", "bundle"):
                st.session_state.pop(key, None)
            st.error(f"Invalid bundle: {exc}")
            bundle = None
    else:
        st.write("Upload a bundle (facts CSV/JSONL/Parquet, decisions CSV/JSONL, "
                 "features JSON, optional lineage CSV/JSONL, optional accesses JSONL).")
        facts = st.file_uploader("facts", type=["csv", "jsonl", "parquet"])
        decisions = st.file_uploader("decisions", type=["csv", "jsonl"])
        features = st.file_uploader("features", type=["json"])
        lineage = st.file_uploader("lineage (optional)", type=["csv", "jsonl"])
        accesses = st.file_uploader("agent accesses (optional)", type=["jsonl"])
        if facts and decisions and features:
            try:
                bundle = load_uploaded_bundle(
                    {
                        "facts": facts,
                        "decisions": decisions,
                        "features": features,
                        "lineage": lineage,
                        "accesses": accesses,
                    }
                )
            except (ValueError, OSError) as exc:
                for key in ("result", "report", "bundle"):
                    st.session_state.pop(key, None)
                st.error(f"Invalid bundle: {exc}")
                bundle = None

    if bundle is None:
        for key in ("result", "report", "bundle"):
            st.session_state.pop(key, None)
        st.stop()

    # A stored result belongs to the exact inputs that produced it:
    # changing the preset, uploads, or visibility mode invalidates it
    # instead of presenting a stale verdict (FIX-R2 review round 15).
    signature = (source, preset, mode, sha256_text(bundle.model_dump_json()))
    if st.session_state.get("signature") != signature:
        for key in ("result", "report", "bundle"):
            st.session_state.pop(key, None)
        st.session_state["signature"] = signature

    autorun = st.query_params.get("autorun") == "1"
    if autorun or st.button("Run Audit", type="primary"):
        try:
            st.session_state["result"], st.session_state["report"] = _audit(
                bundle, mode
            )
            st.session_state["bundle"] = bundle
        except (ValueError, OSError) as exc:
            for key in ("result", "report", "bundle"):
                st.session_state.pop(key, None)
            st.error(f"Audit failed: {exc}")

    result = st.session_state.get("result")
    report = st.session_state.get("report")
    shown_bundle = st.session_state.get("bundle", bundle)
    if result is None or report is None:
        st.write(
            f"Loaded: {len(bundle.facts)} facts, {len(bundle.decisions)} decisions, "
            f"{len(bundle.manifest.nodes)} features, {len(bundle.lineage)} lineage rows. "
            "Press **Run Audit**."
        )
        st.stop()

    summary = report["summary"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Overall", report["status"])
    c2.metric("LEAK", summary.get("LEAK", 0))
    c3.metric("CLEAN", summary.get("CLEAN", 0))
    c4.metric("INDETERMINATE", summary.get("INDETERMINATE", 0))

    decision_ids = [d["decision_id"] for d in report["decisions"]]
    selected = st.selectbox("Decision", decision_ids)
    dec_report = next(d for d in report["decisions"] if d["decision_id"] == selected)
    dec_model = next(d for d in shown_bundle.decisions if d.decision_id == selected)

    tab_overview, tab_timeline, tab_graph, tab_export = st.tabs(
        ["Overview", "Timeline", "Dependency graph", "Export"]
    )
    with tab_overview:
        st.subheader(f"{selected} — {dec_report['status']}")
        st.write(f"Visible records at cutoff: {dec_report['visible_record_count']}")
        for reason in dec_report["reasons"]:
            st.warning(f"Reason: {reason}")
        for v in dec_report["violations"]:
            st.error(
                f"{v['violation_class']} — record `{v['record_id']}` "
                f"feature `{v['feature_id']}`: {v['detail']}"
            )
            if v["witness_path"]:
                st.code(" → ".join(v["witness_path"]))
    with tab_timeline:
        st.plotly_chart(
            build_timeline_figure(shown_bundle, dec_model), use_container_width=True
        )
    with tab_graph:
        graph = build_feature_graph(shown_bundle.manifest)
        hot = dec_report["violations"][0]["witness_path"] if dec_report["violations"] else []
        st.plotly_chart(
            build_dependency_figure(graph, hot), use_container_width=True
        )
        if hot:
            st.code("Shortest witness: " + " → ".join(hot))
    with tab_export:
        st.download_button(
            "Download report.json",
            json.dumps(report, indent=2, sort_keys=True),
            file_name="report.json",
            mime="application/json",
        )
        st.download_button(
            "Download report.md",
            report_to_markdown(report),
            file_name="report.md",
            mime="text/markdown",
        )
        st.code(report_to_markdown(report))


if __name__ == "__main__":
    main()
