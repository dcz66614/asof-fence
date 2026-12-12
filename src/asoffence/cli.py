"""Command-line interface (T007).

Commands:
  asoffence validate --facts F --decisions D --features M [--lineage L] [--accesses A]
                     [--universes U]
  asoffence audit    --facts F --decisions D --features M [--lineage L] [--accesses A]
                     [--universes U] [--mode public|observed] --out DIR [--fail-on-leak]
  asoffence demo     --preset AF-A..AF-F --out DIR [--fail-on-leak]
  asoffence report   REPORT_JSON

Exit codes: 0 = the requested work completed and the report (if any) was
written — the verdict itself is data, not a crash, so LEAK still exits 0
unless --fail-on-leak is given; 1 = audit found LEAK with --fail-on-leak, or
an unexpected internal error; 2 = input/validation error (bad file, bad
schema, dangling reference). Nothing is swallowed: tracebacks go to stderr.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from asoffence.core.classify import INDETERMINATE_CLASSES
from asoffence.core.models import REPORT_SCHEMA, Bundle, VisibilityMode
from asoffence.core.replay import audit_bundle
from asoffence.core.validate import validate_bundle
from asoffence.data.presets import (
    PRESET_DESCRIPTIONS,
    build_preset,
    preset_expected_status,
)
from asoffence.io.loaders import load_bundle
from asoffence.io.report_writer import (
    LIMITATIONS,
    VERSION,
    build_report,
    report_to_markdown,
    sha256_file,
    sha256_text,
    write_report,
)


def _bundle_hashes(paths: dict[str, Path | None]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for name, path in paths.items():
        if path is not None:
            hashes[name] = sha256_file(path)
    return hashes


def _config_for(bundle: Bundle, mode_override: str | None) -> dict:
    modes = sorted({d.visibility_mode.value for d in bundle.decisions})
    policies = sorted({d.cutoff_policy.value for d in bundle.decisions})
    return {
        "mode": mode_override or (modes[0] if len(modes) == 1 else modes),
        "cutoff_policy": policies[0] if len(policies) == 1 else policies,
        "program_version": VERSION,
    }


def _print_summary(report: dict) -> None:
    summary = report["summary"]
    print(
        f"status={report['status']} "
        f"LEAK={summary.get('LEAK', 0)} CLEAN={summary.get('CLEAN', 0)} "
        f"INDETERMINATE={summary.get('INDETERMINATE', 0)} "
        f"REPLAY_ONLY={summary.get('REPLAY_ONLY', 0)}"
    )


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        bundle = load_bundle(
            args.facts, args.decisions, args.features, args.lineage, args.accesses,
            universes_path=args.universes,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"validate: input error: {exc}", file=sys.stderr)
        return 2
    result = validate_bundle(bundle)
    for warning in result.warnings:
        print(f"warning: {warning}")
    if not result.is_valid:
        for error in result.errors:
            print(f"error: {error}", file=sys.stderr)
        return 2
    print(
        f"valid: {len(bundle.facts)} facts, {len(bundle.decisions)} decisions, "
        f"{len(bundle.manifest.nodes)} features, {len(bundle.lineage)} lineage rows"
    )
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    try:
        bundle = load_bundle(
            args.facts, args.decisions, args.features, args.lineage, args.accesses,
            universes_path=args.universes,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"audit: input error: {exc}", file=sys.stderr)
        return 2
    if args.mode:
        mode = VisibilityMode(args.mode.upper())
        for decision in bundle.decisions:
            decision.visibility_mode = mode
    try:
        result = audit_bundle(bundle)
    except ValueError as exc:
        print(f"audit: validation error: {exc}", file=sys.stderr)
        return 2
    paths = {
        "facts": Path(args.facts),
        "decisions": Path(args.decisions),
        "features": Path(args.features),
        "lineage": Path(args.lineage) if args.lineage else None,
        "accesses": Path(args.accesses) if args.accesses else None,
        "universes": Path(args.universes) if args.universes else None,
    }
    report = build_report(result, _bundle_hashes(paths), _config_for(bundle, args.mode))
    json_path, md_path = write_report(report, args.out)
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    _print_summary(report)
    if args.fail_on_leak and report["status"] == "LEAK":
        return 1
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    try:
        bundle = build_preset(args.preset)
    except KeyError as exc:
        print(f"demo: {exc}", file=sys.stderr)
        return 2
    print(f"preset {args.preset}: {PRESET_DESCRIPTIONS[args.preset]}")
    print(f"expected: {preset_expected_status(args.preset)}")
    result = audit_bundle(bundle)
    report = build_report(
        result,
        {f"preset:{args.preset}": sha256_text(bundle.model_dump_json())},
        _config_for(bundle, None),
    )
    json_path, md_path = write_report(report, args.out)
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    _print_summary(report)
    if args.fail_on_leak and report["status"] == "LEAK":
        return 1
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    try:
        report = json.loads(Path(args.report_json).read_text(encoding="utf-8"))
    except (ValueError, FileNotFoundError) as exc:
        print(f"report: input error: {exc}", file=sys.stderr)
        return 2
    problem = _report_problem(report)
    if problem is not None:
        print(f"report: input error: {problem}", file=sys.stderr)
        return 2
    print(report_to_markdown(report))
    return 0


_KNOWN_VIOLATION_CLASSES = INDETERMINATE_CLASSES | {
    "AGENT_WINDOW_MISMATCH",
    "AVAILABILITY_AFTER_CUTOFF",
    "CROSS_ENTITY",
    "FUTURE_EVENT",
    "LATE_REVISION",
}


def _report_problem(report: object) -> str | None:
    """Validate a report's structure and internal consistency.

    The rendered report is audit evidence: statuses, summaries and
    feature aggregates that contradict the decision evidence must be
    rejected, not rendered (FIX-R2 review rounds 12-13).
    """
    required = {
        "schema", "run_id", "generated_at", "program_version",
        "input_hashes", "config", "status", "summary", "decisions",
        "features", "validation_warnings", "limitations",
    }
    if not isinstance(report, dict):
        return "not an AsOfFence report (expected a JSON object)"
    missing = sorted(required - set(report))
    if missing:
        return f"not an AsOfFence report (missing: {missing})"
    if report["schema"] != REPORT_SCHEMA:
        return f"unsupported report schema: {report['schema']!r}"
    for key in ("run_id", "generated_at", "program_version", "status"):
        if not isinstance(report[key], str):
            return f"report {key} must be a string"
    if not report["run_id"]:
        return "report run_id must be non-empty"
    try:
        datetime.strptime(report["generated_at"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return "report generated_at must be a UTC timestamp"
    if not isinstance(report["config"], dict):
        return "report config must be an object"
    if report["limitations"] != LIMITATIONS:
        return "report limitations do not match this program version"
    if not isinstance(report["summary"], dict) or not isinstance(
        report["input_hashes"], dict
    ):
        return "report summary and input_hashes must be objects"
    if not all(
        isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v)
        for v in report["input_hashes"].values()
    ):
        return "report input_hashes values must be SHA-256 hex digests"
    if not isinstance(report["decisions"], list) or not report["decisions"]:
        return "report contains no decisions"
    if not isinstance(report["validation_warnings"], list) or not all(
        isinstance(w, str) for w in report["validation_warnings"]
    ):
        return "report validation_warnings must be a list of strings"
    if not isinstance(report["features"], list):
        return "report features must be a list"
    counts = {"LEAK": 0, "CLEAN": 0, "INDETERMINATE": 0, "REPLAY_ONLY": 0}
    seen_decisions: set[str] = set()
    feature_totals: dict[str, dict] = {}
    witness_by_pair: dict[tuple[str, str, str], list] = {}
    for dec in report["decisions"]:
        if not isinstance(dec, dict):
            return "report decisions must be objects"
        for key in ("decision_id", "status", "violations", "reasons",
                    "visible_record_count"):
            if key not in dec:
                return f"report decision is missing {key!r}"
        if not isinstance(dec["decision_id"], str) or not dec["decision_id"]:
            return "report decision_id must be a non-empty string"
        if dec["decision_id"] in seen_decisions:
            return f"duplicate decision in report: {dec['decision_id']!r}"
        seen_decisions.add(dec["decision_id"])
        if not isinstance(dec["status"], str) or dec["status"] not in counts:
            return f"unknown decision status: {dec['status']!r}"
        if type(dec["visible_record_count"]) is not int or (
            dec["visible_record_count"] < 0
        ):
            return "report visible_record_count must be a non-negative integer"
        if not isinstance(dec["violations"], list) or not isinstance(
            dec["reasons"], list
        ):
            return "report decision violations and reasons must be lists"
        if not all(isinstance(r, str) for r in dec["reasons"]):
            return "report decision reasons must be strings"
        has_leak = has_indeterminate = False
        for violation in dec["violations"]:
            if not isinstance(violation, dict) or not {
                "violation_class", "record_id", "feature_id",
                "witness_path", "detail",
            } <= set(violation):
                return "report violation is missing required fields"
            if not isinstance(violation["violation_class"], str) or not isinstance(
                violation["detail"], str
            ):
                return "report violation_class and detail must be strings"
            if violation["violation_class"] not in _KNOWN_VIOLATION_CLASSES:
                return (
                    f"unknown violation class: {violation['violation_class']!r}"
                )
            for key in ("record_id", "feature_id"):
                if violation[key] is not None and not isinstance(
                    violation[key], str
                ):
                    return f"report violation {key} must be a string or null"
            if not isinstance(violation["witness_path"], list) or not all(
                isinstance(step, str) for step in violation["witness_path"]
            ):
                return "report witness_path must be a list of strings"
            witness = violation["witness_path"]
            if violation["feature_id"] is None:
                if witness:
                    return "agent findings must carry an empty witness_path"
            elif not witness or witness[0] != violation["feature_id"]:
                return "report witness_path does not start at its feature"
            elif violation["record_id"] is None:
                if witness != [violation["feature_id"]]:
                    return "report witness_path contradicts its missing record"
            elif witness[-1] != violation["record_id"]:
                return "report witness_path does not end at its record"
            elif len(witness) < 2:
                return "report witness_path lacks distinct feature/record steps"
            elif len(set(witness[:-1])) != len(witness[:-1]):
                return "report witness_path repeats a DAG node"
            # Unresolved bindings never established a source node, so
            # their witness is exactly [feature, record]; a longer
            # path fabricates a resolved source (round 17, P1-02).
            if violation["violation_class"] in (
                "LINEAGE_SOURCE_UNRESOLVED",
                "LINEAGE_FIELD_UNRESOLVED",
                "MISSING_LINEAGE",
            ) and violation["record_id"] is not None and len(witness) != 2:
                return (
                    "unresolved-lineage witness must be exactly "
                    "[feature_id, record_id]"
                )
            # Findings on the same (decision, feature, record) may
            # mix one resolved binding with unresolved rows: the
            # two-step [feature, record] form may coexist with a
            # single resolved path, but two different resolved paths
            # fabricate attribution (rounds 18-19).
            if (
                violation["feature_id"] is not None
                and violation["record_id"] is not None
                and len(witness) >= 3
            ):
                pair = (
                    dec["decision_id"],
                    violation["feature_id"],
                    violation["record_id"],
                )
                established = witness_by_pair.setdefault(pair, witness)
                if established != witness:
                    return (
                        "report witnesses contradict each other for "
                        f"feature {pair[1]!r} record {pair[2]!r}"
                    )
            if violation["violation_class"] in INDETERMINATE_CLASSES:
                has_indeterminate = True
            else:
                has_leak = True
            fid = violation["feature_id"]
            if fid is not None:
                slot = feature_totals.setdefault(
                    fid, {"feature_id": fid, "violations": 0, "classes": []}
                )
                slot["violations"] += 1
                if violation["violation_class"] not in slot["classes"]:
                    slot["classes"].append(violation["violation_class"])
        expected_status = (
            "LEAK"
            if has_leak
            else "INDETERMINATE"
            if has_indeterminate or dec["reasons"]
            else None
        )
        if expected_status is not None and dec["status"] != expected_status:
            return (
                f"decision {dec['decision_id']!r} status {dec['status']!r} "
                f"contradicts its evidence (expected {expected_status!r})"
            )
        if expected_status is None and dec["status"] not in (
            "CLEAN",
            "REPLAY_ONLY",
        ):
            return (
                f"decision {dec['decision_id']!r} status {dec['status']!r} "
                "contradicts its empty evidence"
            )
        counts[dec["status"]] += 1
    if set(report["summary"]) != set(counts):
        return "report summary keys do not match the status set"
    for key, expected in counts.items():
        value = report["summary"][key]
        if type(value) is not int or value != expected:
            return (
                f"report summary contradicts decisions: {key}={value!r} "
                f"but {expected} decision(s)"
            )
    for entry in report["features"]:
        if not isinstance(entry, dict) or not {
            "feature_id", "violations", "classes",
        } <= set(entry):
            return "report feature aggregate is missing required fields"
        if not isinstance(entry["feature_id"], str):
            return "report feature_id must be a string"
        if type(entry["violations"]) is not int or entry["violations"] < 0:
            return "report feature violations must be a non-negative integer"
        if not isinstance(entry["classes"], list) or not all(
            isinstance(c, str) for c in entry["classes"]
        ):
            return "report feature classes must be a list of strings"
    expected_features = sorted(
        feature_totals.values(), key=lambda d: d["feature_id"]
    )
    if report["features"] != expected_features:
        return "report feature aggregates contradict the violations"
    overall = (
        "LEAK"
        if counts["LEAK"]
        else "INDETERMINATE"
        if counts["INDETERMINATE"]
        else "REPLAY_ONLY"
        if counts["REPLAY_ONLY"]
        else "CLEAN"
    )
    if report["status"] != overall:
        return (
            f"report status {report['status']!r} contradicts decisions "
            f"(expected {overall!r})"
        )
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asoffence", description="AsOfFence PIT auditor")
    sub = parser.add_subparsers(dest="command", required=True)

    p_validate = sub.add_parser("validate", help="validate an input bundle")
    p_validate.add_argument("--facts", required=True)
    p_validate.add_argument("--decisions", required=True)
    p_validate.add_argument("--features", required=True)
    p_validate.add_argument("--lineage")
    p_validate.add_argument("--accesses")
    p_validate.add_argument("--universes", help="JSON object mapping universe IDs to asset lists")
    p_validate.set_defaults(func=cmd_validate)

    p_audit = sub.add_parser("audit", help="audit a bundle and write a report")
    p_audit.add_argument("--facts", required=True)
    p_audit.add_argument("--decisions", required=True)
    p_audit.add_argument("--features", required=True)
    p_audit.add_argument("--lineage")
    p_audit.add_argument("--accesses")
    p_audit.add_argument("--universes", help="JSON object mapping universe IDs to asset lists")
    p_audit.add_argument("--mode", choices=["public", "observed"])
    p_audit.add_argument("--out", required=True)
    p_audit.add_argument("--fail-on-leak", action="store_true")
    p_audit.set_defaults(func=cmd_audit)

    p_demo = sub.add_parser("demo", help="audit one synthetic preset")
    p_demo.add_argument("--preset", required=True, choices=sorted(PRESET_DESCRIPTIONS))
    p_demo.add_argument("--out", required=True)
    p_demo.add_argument("--fail-on-leak", action="store_true")
    p_demo.set_defaults(func=cmd_demo)

    p_report = sub.add_parser("report", help="render a report.json as Markdown")
    p_report.add_argument("report_json")
    p_report.set_defaults(func=cmd_report)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except OSError as exc:
        # Expected filesystem failures (unreadable inputs, unwritable
        # outputs) are input/output errors, not crashes.
        print(f"{args.command}: file error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
