"""Report writer (T007): ``asoffence.report/1`` JSON + Markdown.

Every report binds: run id, program version, input SHA-256 hashes, config
(mode/cutoff per decision), summary counts, per-decision results, per-feature
rollups, violations with BFS witness paths, unknown reasons, and the
limitations statement. Nothing is invented: verdicts come only from the audit.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from asoffence.core.models import REPORT_SCHEMA
from asoffence.core.replay import BundleResult

VERSION = "1.0.0"

LIMITATIONS = (
    "Limitations: this report audits only the declared feature DAG and the "
    "actual lineage supplied. It cannot detect hidden dependencies, undeclared "
    "code paths, or model-internal pre-training memory. A CLEAN verdict means "
    "every audited actual dependency was verified against its available_at / "
    "ingested_at at the decision time; REPLAY_ONLY means no actual lineage was "
    "supplied and nothing about the real strategy is proven. PROXY timestamps "
    "are flagged, never silently trusted. UNKNOWN availability never becomes CLEAN."
)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_report(
    result: BundleResult,
    input_hashes: dict[str, str],
    config: dict,
    run_id: str | None = None,
) -> dict:
    """Build the report dict (schema ``asoffence.report/1``)."""
    run_id = run_id or f"run-{uuid.uuid4().hex[:12]}"
    decisions: list[dict] = []
    by_feature: dict[str, dict] = {}
    for dec in result.decisions:
        violations = [
            {
                "violation_class": f.violation_class,
                "record_id": f.record_id,
                "feature_id": f.feature_id,
                "witness_path": f.witness_path,
                "detail": f.detail,
            }
            for f in dec.findings
        ]
        for f in dec.findings:
            if f.feature_id is None:
                continue
            slot = by_feature.setdefault(
                f.feature_id, {"feature_id": f.feature_id, "violations": 0, "classes": []}
            )
            slot["violations"] += 1
            if f.violation_class not in slot["classes"]:
                slot["classes"].append(f.violation_class)
        decisions.append(
            {
                "decision_id": dec.decision_id,
                "status": dec.status,
                "violations": violations,
                "reasons": dec.reasons,
                "visible_record_count": dec.visible_record_count,
            }
        )
    overall = (
        "LEAK"
        if result.summary.get("LEAK", 0)
        else "INDETERMINATE"
        if result.summary.get("INDETERMINATE", 0)
        else "REPLAY_ONLY"
        if result.summary.get("REPLAY_ONLY", 0)
        else "CLEAN"
        if decisions
        else "INDETERMINATE"
    )
    return {
        "schema": REPORT_SCHEMA,
        "run_id": run_id,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "program_version": VERSION,
        "input_hashes": input_hashes,
        "config": config,
        "status": overall,
        "summary": result.summary,
        "decisions": decisions,
        "features": sorted(by_feature.values(), key=lambda d: d["feature_id"]),
        "validation_warnings": result.validation_warnings,
        "limitations": LIMITATIONS,
    }


def _md(value: object) -> str:
    """Escape an untrusted display string for Markdown interpolation.

    Identifiers come from user data; embedded newlines or backticks
    must not break out of their line or code span and fabricate
    report structure (FIX-R2 review round 11, P2-01).
    """
    text = str(value)
    for separator in ("\r", "\n", "\x0b", "\x0c", "\x85", " ", " "):
        text = text.replace(separator, " ")
    return (
        text.replace("\\", "\\\\")
        .replace("`", "\\`")
        .replace("<", "\\<")
        .replace(">", "\\>")
    )


def report_to_markdown(report: dict) -> str:
    lines: list[str] = []
    lines.append(f"# AsOfFence Audit Report — {_md(report['run_id'])}")
    lines.append("")
    lines.append(f"- Schema: `{_md(report['schema'])}`")
    lines.append(f"- Program version: {_md(report['program_version'])}")
    lines.append(f"- Generated at: {_md(report['generated_at'])} (UTC)")
    lines.append(f"- Overall status: **{_md(report['status'])}**")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    for key in ("LEAK", "CLEAN", "INDETERMINATE", "REPLAY_ONLY"):
        lines.append(f"- {key}: {report['summary'].get(key, 0)}")
    lines.append("")
    lines.append("## Input hashes (SHA-256)")
    lines.append("")
    for name, digest in sorted(report["input_hashes"].items()):
        lines.append(f"- `{_md(name)}`: `{_md(digest)}`")
    lines.append("")
    lines.append("## Decisions")
    lines.append("")
    for dec in report["decisions"]:
        lines.append(f"### {_md(dec['decision_id'])} — {_md(dec['status'])}")
        lines.append("")
        lines.append(f"- Visible records at cutoff: {dec['visible_record_count']}")
        for reason in dec["reasons"]:
            lines.append(f"- Reason: `{_md(reason)}`")
        for v in dec["violations"]:
            lines.append(
                f"- **{_md(v['violation_class'])}** record `{_md(v['record_id'])}` "
                f"feature `{_md(v['feature_id'])}` — {_md(v['detail'])}"
            )
            if v["witness_path"]:
                witness = " → ".join(_md(step) for step in v["witness_path"])
                lines.append(f"  - Witness: `{witness}`")
        lines.append("")
    if report["validation_warnings"]:
        lines.append("## Warnings")
        lines.append("")
        for warning in report["validation_warnings"]:
            lines.append(f"- {_md(warning)}")
        lines.append("")
    lines.append("## Limitations")
    lines.append("")
    lines.append(report["limitations"])
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict, out_dir: str | Path) -> tuple[Path, Path]:
    """Write ``report.json`` + ``report.md`` into ``out_dir``. Returns both paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "report.json"
    md_path = out / "report.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    md_path.write_text(report_to_markdown(report), encoding="utf-8")
    return json_path, md_path


__all__ = [
    "VERSION",
    "LIMITATIONS",
    "sha256_file",
    "sha256_text",
    "build_report",
    "report_to_markdown",
    "write_report",
]
