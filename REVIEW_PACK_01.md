# P045 AsOfFence — Review Pack 01 (frozen source)

- Generated: 2026-12-12T16:28:49Z
- Code commit: `232b554d82ccce14b896efbc5d4fa540c151817c` (last commit touching src/tests/scripts/docs/examples; the embedded files are byte-identical to this commit's tree)
- Review-pack generation commit (HEAD at generation): `e50ea9cc58deb8aeb8496af350ca18b6ef2956d0`
- Freeze commit: the commit containing this pack — recorded in `FREEZE.md` (coordinator dir) and the review brief; a file cannot contain its own commit hash. See `RELEASE_MANIFEST.json` `commits`.
- Files embedded: 24 (every `src/asoffence/**/*.py`)
- Each section gives the file's SHA-256, then the file verbatim.

## `src/asoffence/__init__.py`

SHA-256: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`

```python

```

## `src/asoffence/cli.py`

SHA-256: `459c5a82cacf41ab484748854068920dbf81edb71dd0274193bdf5d9a5c1b111`

```python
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
```

## `src/asoffence/core/__init__.py`

SHA-256: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`

```python

```

## `src/asoffence/core/classify.py`

SHA-256: `f2bf1324ac7aca2acac3ec07745f078f8930f3e6a12de7b8b335718dd00143e4`

```python
"""Violation classification + BFS witness (T006).

Implements the frozen precedence from ``tests/oracle/cases.py`` independently
of the oracle (different code, same contract; parity is tested in T011):

  per lineage row: missing references > asset isolation (deterministic; a
  LEAK-class asset finding is terminal) > unknown availability > future
  event-time checks > late revision > late availability. Schedules are
  checked by availability.
  per decision with lineage: check each feature and its reachable source
  NODES for coverage (FIX-R2: per node, never per field name).
  per agent access: AGENT_WINDOW_MISMATCH, else LINEAGE_INCOMPLETE reason.

FIX-T013 additions (independent review, 2026-12-10):
  per lineage row, an additive INDETERMINATE finding that does not replace the
  row's own classification (a late record stays LEAK while the missing
  evidence is disclosed):
    - LINEAGE_FIELD_UNRESOLVED: the row's field has no DAG source node
      reachable from the feature, so no real witness path exists.
  per agent access: returned records are checked against the EFFECTIVE
  availability time (max(available_at, ingested_at) in OBSERVED mode) at
  the moment the agent returned them; an UNKNOWN-basis (or otherwise
  undeterminable) returned record is an INDETERMINATE reason, never CLEAN.

FIX-R2 additions (GPT final review R2, 2026-12-12):
  - P1-R2-01: every lineage row is bound to one concrete source node
    (explicit ``source_node_id``, or the unique reachable source providing
    the record's field). A row that cannot be bound — ambiguous field with
    no ``source_node_id``, or an invalid explicit binding — is
    LINEAGE_SOURCE_UNRESOLVED (INDETERMINATE, additive) and covers no
    branch. Branch coverage counts bound source nodes; the witness BFS
    targets the bound node, so a record can never be attributed to a
    same-field sibling node.
  - P2-R2-01: asset-isolation findings need no timing, so they are
    reported even when availability is UNKNOWN (or undeterminable in
    OBSERVED mode); only the temporal checks stay gated on a determinable
    effective time. An established CROSS_ENTITY is never hidden by
    UNKNOWN_AVAILABILITY.

Status aggregation per decision: any LEAK-class finding -> LEAK; else any
INDETERMINATE reason -> INDETERMINATE; else no lineage rows -> REPLAY_ONLY;
else CLEAN. INDETERMINATE_CLASSES lists findings that contribute uncertainty
to the decision verdict.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from asoffence.core.graph import FeatureGraph, build_feature_graph
from asoffence.core.models import (
    AgentAccess,
    AvailabilityBasis,
    Bundle,
    CutoffPolicy,
    Decision,
    EventTimeKind,
    FactRecord,
    LineageRow,
)
from asoffence.core.validate import normalize_bundle, validate_bundle
from asoffence.core.visibility import effective_available_at, is_eligible
from asoffence.core.witness import find_minimal_witness

LEAK_CLASSES = frozenset(
    {
        "AVAILABILITY_AFTER_CUTOFF",
        "FUTURE_EVENT",
        "CROSS_ENTITY",
        "LATE_REVISION",
        "AGENT_WINDOW_MISMATCH",
    }
)
INDETERMINATE_CLASSES = frozenset(
    {
        "UNKNOWN_AVAILABILITY",
        "MISSING_LINEAGE",
        "UNIVERSE_MISMATCH",
        "UNIVERSE_MEMBERSHIP_UNVERIFIED",
        "LINEAGE_FIELD_UNRESOLVED",
        "LINEAGE_SOURCE_UNRESOLVED",
        "EVENT_TIME_KIND_UNKNOWN",
    }
)


@dataclass
class Finding:
    violation_class: str
    record_id: str | None
    feature_id: str | None
    witness_path: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class DecisionResult:
    decision_id: str
    status: str  # LEAK | CLEAN | INDETERMINATE | REPLAY_ONLY
    findings: list[Finding] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    visible_record_count: int = 0


def _resolve_source_binding(
    graph: FeatureGraph, feature_id: str, fact: FactRecord, source_node_id: str | None
) -> tuple[str | None, str | None, str]:
    """Bind a lineage row to one concrete DAG source node (FIX-R2 P1-R2-01).

    Returns ``(bound_node_id, problem_class, detail)``. Exactly one of
    ``bound_node_id`` / ``problem_class`` is set:

    - bound: the explicit ``source_node_id`` names a reachable source node
      providing the record's field, or the field has exactly one reachable
      source node and the binding is inferred.
    - LINEAGE_FIELD_UNRESOLVED: no reachable source node provides the field.
    - LINEAGE_SOURCE_UNRESOLVED: source nodes provide the field but the row
      does not identify a unique one (ambiguous without ``source_node_id``,
      or the explicit binding is invalid). The row covers no branch.
    """
    candidates = graph.source_nodes_for_field(feature_id, fact.field)
    # An explicit binding is judged first (FIX-R2 review P2-01): a supplied
    # source_node_id that is invalid is LINEAGE_SOURCE_UNRESOLVED even when
    # the field also has no reachable source on this feature — the binding
    # assertion is the more specific defect.
    if source_node_id is not None:
        if source_node_id in candidates:
            return source_node_id, None, ""
        node = graph.nodes.get(source_node_id)
        if node is None:
            detail = (
                f"source_node_id {source_node_id!r} does not exist "
                "in the feature manifest"
            )
        elif node.get("kind") != "source":
            detail = f"source_node_id {source_node_id!r} is not a source node"
        elif graph.source_fields()[source_node_id] != fact.field:
            detail = (
                f"source_node_id {source_node_id!r} provides field "
                f"{graph.source_fields()[source_node_id]!r}, not the "
                f"record's field {fact.field!r}"
            )
        else:
            detail = (
                f"source_node_id {source_node_id!r} is not reachable "
                f"from feature {feature_id!r}"
            )
        return None, "LINEAGE_SOURCE_UNRESOLVED", detail
    if not candidates:
        return (
            None,
            "LINEAGE_FIELD_UNRESOLVED",
            "lineage field has no DAG source node reachable from the feature",
        )
    if len(candidates) == 1:
        return candidates[0], None, ""
    return (
        None,
        "LINEAGE_SOURCE_UNRESOLVED",
        (
            f"lineage row does not identify a unique source node for field "
            f"{fact.field!r} (reachable sources: {', '.join(candidates)}); "
            "supply source_node_id"
        ),
    )


def _resolve_row_bindings(
    graph: FeatureGraph, rows: list[LineageRow], facts: dict[str, FactRecord]
) -> list[tuple[str | None, str | None, str]]:
    """Resolve every row's binding for one decision, demoting contradictions.

    A record enters a decision's pipeline through exactly one source node.
    If two rows of the same decision bind one record to different nodes,
    at least one assertion is false and the auditor cannot tell which —
    every row for that record becomes LINEAGE_SOURCE_UNRESOLVED and covers
    no branch (FIX-R2 review P1-01). Rows whose record or feature is
    missing get a placeholder binding; ``_classify_row`` reports those as
    MISSING_LINEAGE before consulting the binding.
    """
    resolved: list[tuple[str | None, str | None, str]] = []
    nodes_by_record: dict[str, set[str]] = {}
    for row in rows:
        fact = facts.get(row.source_record_id)
        if fact is None or row.feature_id not in graph.nodes:
            resolved.append((None, None, ""))
            continue
        binding = _resolve_source_binding(
            graph, row.feature_id, fact, row.source_node_id
        )
        resolved.append(binding)
        if binding[0] is not None:
            nodes_by_record.setdefault(row.source_record_id, set()).add(binding[0])
    conflicted = {rid for rid, ns in nodes_by_record.items() if len(ns) > 1}
    if not conflicted:
        return resolved
    demoted: list[tuple[str | None, str | None, str]] = []
    for row, binding in zip(rows, resolved, strict=True):
        # Demote every resolved row for a conflicted record — including
        # rows that were already unresolved on their own (FIX-R2 review
        # round 2, P2-01): the contradiction is the governing defect.
        # Placeholder bindings (missing record/feature) stay untouched so
        # MISSING_LINEAGE keeps precedence.
        if row.source_record_id in conflicted and binding != (None, None, ""):
            ns = ", ".join(sorted(nodes_by_record[row.source_record_id]))
            demoted.append(
                (
                    None,
                    "LINEAGE_SOURCE_UNRESOLVED",
                    f"record is bound to multiple source nodes ({ns}) "
                    "within this decision; contradictory lineage",
                )
            )
        else:
            demoted.append(binding)
    return demoted


def _asset_isolation_findings(
    bundle: Bundle,
    node: dict,
    decision: Decision,
    row: LineageRow,
    fact: FactRecord,
    witness: list[str],
) -> tuple[list[Finding], bool]:
    """Deterministic asset-isolation checks; needs no timing evidence.

    Returns ``(findings, terminal)``. ``terminal`` is True when a LEAK-class
    asset finding fired (consumer mismatch, same_asset source mismatch, or
    a source outside the declared universe member list): the precedence
    chain stops there because the row provably consumed another asset's
    data. Universe-uncertainty findings (UNIVERSE_MISMATCH,
    UNIVERSE_MEMBERSHIP_UNVERIFIED) are additive — they disclose missing
    membership evidence without suppressing confirmed temporal leaks
    (FIX-R1 review P1-01).

    FIX-R2 P2-R2-01: these checks run even when availability is UNKNOWN,
    so an established CROSS_ENTITY is never hidden by missing timing
    evidence.
    """
    findings: list[Finding] = []
    if row.consumer_asset_id != decision.asset_id:
        findings.append(
            Finding(
                violation_class="CROSS_ENTITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="lineage consumer asset differs from the decision asset",
            )
        )
        return findings, True
    scope = node.get("scope", "same_asset")
    if scope == "same_asset" and fact.asset_id != decision.asset_id:
        findings.append(
            Finding(
                violation_class="CROSS_ENTITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="same_asset feature consumed a record from another asset",
            )
        )
        return findings, True
    if scope == "cross_asset":
        feature_universe = node.get("universe_id")
        decision_universe = decision.universe_id
        if (
            feature_universe is not None
            and decision_universe is not None
            and feature_universe != decision_universe
        ):
            findings.append(
                Finding(
                    violation_class="UNIVERSE_MISMATCH",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="cross_asset feature universe differs from the decision universe",
                )
            )
        members = (
            bundle.universe_members.get(feature_universe) if feature_universe is not None else None
        )
        if members is None:
            findings.append(
                Finding(
                    violation_class="UNIVERSE_MEMBERSHIP_UNVERIFIED",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail=(
                        "no member list declared for the feature universe, membership unverified"
                    ),
                )
            )
        elif fact.asset_id not in members:
            findings.append(
                Finding(
                    violation_class="CROSS_ENTITY",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="source asset is not a declared member of the feature universe",
                )
            )
            return findings, True
    return findings, False


def _classify_row(
    bundle: Bundle,
    graph: FeatureGraph,
    decision: Decision,
    row: LineageRow,
    facts: dict[str, FactRecord],
    witness_cache: dict[tuple[str, str], list[str]],
    binding: tuple[str | None, str | None, str],
) -> list[Finding]:
    """Classify one lineage row. Returns the row's findings (possibly empty).

    At most one finding comes from the frozen precedence chain's temporal
    tail (future event > late revision > late availability); the additive
    INDETERMINATE findings (binding problems, universe uncertainty,
    UNKNOWN availability, EVENT_TIME_KIND_UNKNOWN) are appended alongside
    so missing evidence is disclosed instead of silently absorbed — a late
    record stays LEAK while the gap is named.
    """
    fact = facts.get(row.source_record_id)
    if fact is None:
        return [
            Finding(
                violation_class="MISSING_LINEAGE",
                record_id=row.source_record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, row.source_record_id],
                detail="lineage references a record that does not exist",
            )
        ]
    node = graph.nodes.get(row.feature_id)
    if node is None:
        return [
            Finding(
                violation_class="MISSING_LINEAGE",
                record_id=row.source_record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, row.source_record_id],
                detail="lineage references a feature that does not exist",
            )
        ]
    if node.get("kind") != "feature":
        # FIX-R2 review P1-02: lineage endpoints are consuming features. A
        # source node cannot consume lineage; without this check a
        # zero-feature manifest plus a source row audits vacuously CLEAN.
        # (validate_bundle rejects such bundles; this covers direct
        # audit_lineage calls.)
        return [
            Finding(
                violation_class="MISSING_LINEAGE",
                record_id=row.source_record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, row.source_record_id],
                detail="lineage references a source node, not a feature",
            )
        ]
    findings: list[Finding] = []
    # FIX-R2 P1-R2-01: bind the row to a concrete source node (resolved
    # per decision by _resolve_row_bindings, contradictions demoted). The
    # witness BFS targets the bound node; an unbound row gets no
    # fabricated DAG path, only [feature, record] plus the binding finding.
    bound_node, problem_class, problem_detail = binding
    if bound_node is not None:
        cache_key = (row.feature_id, bound_node)
        node_path = witness_cache.get(cache_key)
        if node_path is None:
            # Single source of truth for the witness path is
            # find_minimal_witness (FIX-T013 F-04); the cache stores only
            # its record-independent node prefix.
            node_path = find_minimal_witness(
                graph, row.feature_id, fact.record_id, bound_node
            )[:-1]
            witness_cache[cache_key] = node_path
        witness = node_path + [fact.record_id]
    else:
        witness = [row.feature_id, fact.record_id]
        assert problem_class is not None
        findings.append(
            Finding(
                violation_class=problem_class,
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, fact.record_id],
                detail=problem_detail,
            )
        )
    # Asset isolation is deterministic: it runs before (and independently
    # of) the availability checks, so UNKNOWN availability cannot hide an
    # established CROSS_ENTITY (FIX-R2 P2-R2-01).
    asset_findings, asset_terminal = _asset_isolation_findings(
        bundle, node, decision, row, fact, witness
    )
    findings.extend(asset_findings)
    # FIX-R2 review P1-03: UNKNOWN_AVAILABILITY carries the same witness
    # as every other finding on the row — the full DAG path through the
    # bound source node when bound, [feature, record] only when unbound.
    if fact.availability_basis is AvailabilityBasis.UNKNOWN:
        findings.append(
            Finding(
                violation_class="UNKNOWN_AVAILABILITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="availability basis is UNKNOWN",
            )
        )
        return findings
    eff = effective_available_at(fact, decision.visibility_mode)
    if eff is None:
        findings.append(
            Finding(
                violation_class="UNKNOWN_AVAILABILITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="OBSERVED mode requires ingested_at",
            )
        )
        return findings
    if asset_terminal:
        return findings
    if (
        fact.event_time_kind is not EventTimeKind.PREANNOUNCED_SCHEDULE
        and fact.event_time is not None
        and fact.event_time > decision.decision_time
    ):
        if fact.event_time_kind is EventTimeKind.UNKNOWN:
            # Additive (FIX-R1 re-review P1-01): kind uncertainty discloses
            # missing evidence but must not suppress an independently
            # established LATE_REVISION / AVAILABILITY_AFTER_CUTOFF below.
            findings.append(
                Finding(
                    violation_class="EVENT_TIME_KIND_UNKNOWN",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="event_time is after the decision time and its kind is undeclared",
                )
            )
        else:
            findings.append(
                Finding(
                    violation_class="FUTURE_EVENT",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="event_time is after the decision time",
                )
            )
            return findings
    if fact.supersedes_id is not None and fact.supersedes_id in facts:
        old = facts[fact.supersedes_id]
        old_eligible = is_eligible(
            old, decision.decision_time, decision.visibility_mode, decision.cutoff_policy
        )
        late = is_eligible(
            fact,
            decision.decision_time,
            decision.visibility_mode,
            decision.cutoff_policy,
        )
        if old_eligible is True and late is False:
            findings.append(
                Finding(
                    violation_class="LATE_REVISION",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="revision visible only after the decision time",
                )
            )
            return findings
    # eff is already computed (and non-None) above; compare directly
    # instead of recomputing it inside is_eligible.
    if decision.cutoff_policy is CutoffPolicy.INCLUSIVE:
        eligible = eff <= decision.decision_time
    else:
        eligible = eff < decision.decision_time
    if not eligible:
        findings.append(
            Finding(
                violation_class="AVAILABILITY_AFTER_CUTOFF",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="effective availability is not before the decision time",
            )
        )
        return findings
    return findings


def audit_lineage(
    bundle: Bundle,
    graph: FeatureGraph,
    decision: Decision,
    rows: list[LineageRow] | None = None,
    accesses: list[AgentAccess] | None = None,
    facts: dict[str, FactRecord] | None = None,
    *,
    _trusted: bool = False,
) -> tuple[list[Finding], list[str]]:
    """Audit one decision's lineage + agent accesses.

    Returns (findings, reasons). ``reasons`` records causes of indeterminacy,
    including those without a finding (e.g. LINEAGE_INCOMPLETE agent calls).

    ``rows`` / ``accesses`` / ``facts`` may be pre-built for this decision;
    when omitted they are built here. Callers auditing many decisions
    (``audit_bundle``) MUST pre-group: rebuilding the facts index or filtering
    the full lineage list per decision is O(D x N).

    Direct callers get the same audit-boundary normalization as
    ``audit_bundle``: the bundle is normalized and the decision is
    re-resolved by its canonical id, so wrong-typed copied models and
    custom string equality cannot misattribute evidence (FIX-R2
    review round 19). ``_trusted`` is the internal fast path for
    ``audit_bundle``, whose inputs are already normalized.
    """
    if not _trusted:
        bundle = normalize_bundle(bundle)
        validate_bundle(bundle).raise_if_invalid()
        # The supplied graph may predate manifest changes; rebuild it
        # from the normalized manifest (FIX-R2 review round 20).
        graph = build_feature_graph(bundle.manifest)
        selector = str.__str__(decision.decision_id)
        canonical = next(
            (d for d in bundle.decisions if d.decision_id == selector), None
        )
        if canonical is None:
            raise ValueError(f"unknown decision {decision.decision_id!r}")
        decision = canonical
        rows = None
        accesses = None
        facts = None
    if facts is None:
        facts = {f.record_id: f for f in bundle.facts}
    findings: list[Finding] = []
    reasons: list[str] = []
    witness_cache: dict[tuple[str, str], list[str]] = {}
    if rows is None:
        rows = [r for r in bundle.lineage if r.decision_id == decision.decision_id]
    if accesses is None:
        accesses = [
            a for a in bundle.agent_accesses if a.decision_id == decision.decision_id
        ]
    bindings = _resolve_row_bindings(graph, rows, facts)
    if rows:
        covered = {r.feature_id for r in rows}
        for fid, node in graph.nodes.items():
            if node.get("kind") == "feature" and fid not in covered:
                findings.append(
                    Finding(
                        violation_class="MISSING_LINEAGE",
                        record_id=None,
                        feature_id=fid,
                        witness_path=[fid],
                        detail="feature has no lineage row for this decision",
                    )
                )
                reasons.append(f"MISSING_LINEAGE:{fid}")
        # FIX-R2 P1-R2-01: coverage is per reachable source NODE. A row
        # covers only the branch it binds to; an unbound row (ambiguous or
        # invalid source_node_id, or a contradictory multi-node binding)
        # covers nothing, so same-field sibling nodes can no longer mask
        # a missing branch.
        covered_nodes: dict[str, set[str]] = {}
        for row, binding in zip(rows, bindings, strict=True):
            if binding[0] is not None:
                covered_nodes.setdefault(row.feature_id, set()).add(binding[0])
        reachable_nodes = graph.reachable_source_nodes()
        for fid, node in graph.nodes.items():
            if node.get("kind") == "feature" and fid in covered:
                have = covered_nodes.get(fid, set())
                for node_id in sorted(reachable_nodes[fid] - have):
                    findings.append(
                        Finding(
                            violation_class="MISSING_LINEAGE",
                            record_id=None,
                            feature_id=fid,
                            witness_path=[fid],
                            detail=(
                                f"feature dependency branch '{node_id}' has no lineage "
                                "source record for this decision"
                            ),
                        )
                    )
                    reasons.append(f"MISSING_LINEAGE:{fid}:{node_id}")
    for row, binding in zip(rows, bindings, strict=True):
        for finding in _classify_row(
            bundle, graph, decision, row, facts, witness_cache, binding
        ):
            findings.append(finding)
            if finding.violation_class in INDETERMINATE_CLASSES:
                reasons.append(f"{finding.violation_class}:{finding.record_id}")

    for access in accesses:
        mismatch, indeterminate, offender = _agent_mismatch(access, decision, facts)
        reasons.extend(indeterminate)
        if mismatch:
            findings.append(
                Finding(
                    violation_class="AGENT_WINDOW_MISMATCH",
                    # Only name a record when one provably offends; a
                    # window-only crossing must not arbitrarily blame
                    # the first returned record (FIX-R2 review round 9).
                    record_id=offender,
                    feature_id=None,
                    witness_path=[],
                    detail="agent access crosses the decision time",
                )
            )
        if not access.record_ids:
            reasons.append(f"LINEAGE_INCOMPLETE:{access.agent_id}")
    return findings, reasons


def _agent_mismatch(
    access: AgentAccess, decision: Decision, facts: dict[str, FactRecord]
) -> tuple[bool, list[str], str | None]:
    """Check one agent access.

    Returns ``(mismatch, indeterminate_reasons, offender_record_id)``.
    ``offender_record_id`` is the first returned record that provably
    crosses the decision time (None when only the window/return time
    itself crosses). ``mismatch`` is True when
    the access provably crosses the decision time (LEAK). ``indeterminate``
    holds INDETERMINATE reasons for returned records whose availability
    cannot be determined — an UNKNOWN-basis (or otherwise undeterminable)
    record is never CLEAN, per spec §0.4.

    FIX-T013 F-01: the old check looked only at ``available_at``. In
    OBSERVED mode the effective time is ``max(available_at, ingested_at)``,
    and the relevant moment is when the agent returned the record: the
    agent cannot have had a record whose effective time is after
    ``returned_at``. (The ``effective > decision_time`` clause is subsumed
    by the ``returned_at`` clause whenever ``returned_at`` is on time; it
    is kept so the decision-time reading of the rule is explicit.)

    FIX-R1 (independent review P1-02): returned records are actual
    consumption, so they get the same event-time semantics as lineage rows
    (§9.2) — a returned future OBSERVATION is a mismatch, a future
    UNKNOWN-kind event is INDETERMINATE, a PREANNOUNCED_SCHEDULE is judged
    by its announcement availability. The decision-time comparison honours
    the cutoff policy: under ``strict_before``, an effective time equal to
    the decision time is not eligible.
    """
    mismatch = False
    indeterminate: list[str] = []
    offender: str | None = None
    if access.returned_at > decision.decision_time:
        mismatch = True
    if (
        access.requested_window_end is not None
        and access.requested_window_end > decision.decision_time
    ):
        mismatch = True
    # FIX-R2 review round 4, P1-04: every supplied window endpoint is
    # judged. A window starting after the decision lies entirely in the
    # future; a window with a start but no end is unbounded, so its
    # scope crosses the decision time by construction. (An end-only
    # window ending at or before the decision is confined.)
    if access.requested_window_start is not None and (
        access.requested_window_start > decision.decision_time
        or access.requested_window_end is None
    ):
        mismatch = True
    for rid in access.record_ids:
        fact = facts.get(rid)
        if fact is None:
            continue
        if fact.availability_basis is AvailabilityBasis.UNKNOWN:
            indeterminate.append(f"UNKNOWN_AVAILABILITY:{rid}")
            continue
        eff = effective_available_at(fact, decision.visibility_mode)
        if eff is None:
            indeterminate.append(f"UNKNOWN_AVAILABILITY:{rid}")
            continue
        if decision.cutoff_policy is CutoffPolicy.INCLUSIVE:
            eligible = eff <= decision.decision_time
        else:
            eligible = eff < decision.decision_time
        if eff > access.returned_at or not eligible:
            mismatch = True
            if offender is None:
                offender = rid
        if (
            fact.event_time is not None
            and fact.event_time > decision.decision_time
            and fact.event_time_kind is not EventTimeKind.PREANNOUNCED_SCHEDULE
        ):
            if fact.event_time_kind is EventTimeKind.UNKNOWN:
                indeterminate.append(f"EVENT_TIME_KIND_UNKNOWN:{rid}")
            else:
                mismatch = True
                if offender is None:
                    offender = rid
    return mismatch, indeterminate, offender


def aggregate_status(findings: list[Finding], reasons: list[str], has_lineage: bool) -> str:
    if any(f.violation_class in LEAK_CLASSES for f in findings):
        return "LEAK"
    if reasons:
        return "INDETERMINATE"
    if not has_lineage:
        return "REPLAY_ONLY"
    return "CLEAN"


__all__ = [
    "LEAK_CLASSES",
    "INDETERMINATE_CLASSES",
    "Finding",
    "DecisionResult",
    "find_minimal_witness",
    "audit_lineage",
    "aggregate_status",
]
```

## `src/asoffence/core/graph.py`

SHA-256: `64b75f369c092384f591a1c53c81f7f03f747d04783ff20618bf7494a51f7d7a`

```python
"""Feature DAG engine (T004).

Builds the declarative feature graph from a manifest, rejects cycles and
dangling parents (fail closed), and answers topological order + BFS shortest
paths with a deterministic tie-break (neighbours in lexicographic order).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from asoffence.core.models import (
    FeatureManifest,
    FeatureNode,
    feature_node_field_types_ok,
    feature_node_invariant_errors,
)


@dataclass
class FeatureGraph:
    nodes: dict[str, dict] = field(default_factory=dict)
    parents: dict[str, list[str]] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    topo_order: list[str] = field(default_factory=list)

    def source_fields(self) -> Mapping[str, str]:
        """source node id -> field it provides (last dotted segment).

        Cached on the graph: the witness BFS asks for this per lineage row.
        The cached mapping is immutable so callers cannot change audit
        results by mutating it (FIX-R1 re-review P2-01).
        """
        cached = self.__dict__.get("_source_fields")
        if cached is not None:
            return cached
        fields = MappingProxyType(
            {
                nid: nid.rsplit(".", 1)[-1]
                for nid, node in self.nodes.items()
                if node.get("kind") == "source"
            }
        )
        self.__dict__["_source_fields"] = fields
        return fields

    def reachable_source_fields(self) -> Mapping[str, frozenset[str]]:
        """Map each node to the source fields it provides or depends on.

        Computed once and cached on the graph: audit_lineage asks for this
        per decision, and recomputing the topo union per decision is wasted
        work on large bundles. Immutable (proxy + frozensets) for the same
        reason as ``source_fields``.
        """
        cached = self.__dict__.get("_reachable_source_fields")
        if cached is not None:
            return cached
        sources = self.source_fields()
        fields: dict[str, frozenset[str]] = {}
        for node in self.topo_order:
            fields[node] = (
                frozenset({sources[node]})
                if node in sources
                else frozenset().union(*(fields[parent] for parent in self.parents[node]))
            )
        frozen = MappingProxyType(fields)
        self.__dict__["_reachable_source_fields"] = frozen
        return frozen

    def reachable_source_nodes(self) -> Mapping[str, frozenset[str]]:
        """Map each node to the source node ids it is or depends on.

        FIX-R2 (P1-R2-01): branch coverage and lineage binding are per
        source NODE, not per field name — two source nodes providing the
        same field (``vendor_a.eps`` / ``vendor_b.eps``) are distinct
        dependency branches and must never be merged. Cached and immutable
        like ``reachable_source_fields``.
        """
        cached = self.__dict__.get("_reachable_source_nodes")
        if cached is not None:
            return cached
        sources = self.source_fields()
        nodes: dict[str, frozenset[str]] = {}
        for node in self.topo_order:
            nodes[node] = (
                frozenset({node})
                if node in sources
                else frozenset().union(*(nodes[parent] for parent in self.parents[node]))
            )
        frozen = MappingProxyType(nodes)
        self.__dict__["_reachable_source_nodes"] = frozen
        return frozen

    def source_nodes_for_field(self, feature_id: str, field: str) -> tuple[str, ...]:
        """Reachable source nodes of ``feature_id`` providing ``field``, sorted.

        The candidate set for binding a lineage row: exactly one candidate
        means the binding is unambiguous; zero means the field has no DAG
        source; more than one means the row must name its source node.
        """
        feature_id = str.__str__(feature_id)
        field = str.__str__(field)
        cache: dict[tuple[str, str], tuple[str, ...]] = self.__dict__.setdefault(
            "_field_bindings", {}
        )
        key = (feature_id, field)
        if key not in cache:
            fields = self.source_fields()
            cache[key] = tuple(
                sorted(
                    nid
                    for nid in self.reachable_source_nodes().get(
                        feature_id, frozenset()
                    )
                    if fields[nid] == field
                )
            )
        return cache[key]

    def shortest_path_to_node(self, start: str, target_node: str) -> list[str]:
        """BFS fewest-edge path from ``start`` to the source node ``target_node``.

        FIX-R2 (P1-R2-01): the witness targets the concrete bound source
        node, so a vendor_b record can never produce a path through
        vendor_a. Returns ``[start]`` when the target is not reachable
        (callers only ask for bound, hence reachable, targets; the
        fallback keeps the function total). Cached per (start, target).
        """
        start = str.__str__(start)
        target_node = str.__str__(target_node)
        if start not in self.nodes:
            raise ValueError(f"unknown feature {start!r}")
        cache: dict[tuple[str, str], list[str]] = self.__dict__.setdefault(
            "_witness_node_cache", {}
        )
        key = (start, target_node)
        if key in cache:
            return list(cache[key])
        queue: deque[list[str]] = deque([[start]])
        seen = {start}
        result = [start]
        while queue:
            path = queue.popleft()
            node = path[-1]
            if node == target_node:
                result = path
                break
            for nxt in sorted(self.parents.get(node, [])):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(path + [nxt])
        cache[key] = result
        return list(result)

    def shortest_path_to_field(self, start: str, target_field: str) -> list[str]:
        """BFS fewest-edge path from ``start`` to a source node for ``target_field``.

        Returns ``[start]`` when no such source node is reachable. Results
        are cached on the graph: the path depends only on (start, field),
        and a large audit asks for the same pairs once per decision.
        """
        start = str.__str__(start)
        target_field = str.__str__(target_field)
        if start not in self.nodes:
            raise ValueError(f"unknown feature {start!r}")
        cache: dict[tuple[str, str], list[str]] = self.__dict__.setdefault(
            "_witness_cache", {}
        )
        key = (start, target_field)
        if key in cache:
            return list(cache[key])
        fields = self.source_fields()
        queue: deque[list[str]] = deque([[start]])
        seen = {start}
        result = [start]
        while queue:
            path = queue.popleft()
            node = path[-1]
            if node in fields and fields[node] == target_field:
                result = path
                break
            for nxt in sorted(self.parents.get(node, [])):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(path + [nxt])
        cache[key] = result
        return list(result)


def build_feature_graph(manifest: FeatureManifest) -> FeatureGraph:
    """Build and validate the feature DAG. Raises ValueError on any defect."""
    if not isinstance(manifest, FeatureManifest):
        raise ValueError(
            f"manifest must be a FeatureManifest; got {type(manifest).__name__}"
        )
    if type(getattr(manifest, "nodes", None)) is not list:
        raise ValueError("manifest.nodes must be a list")
    seen: set[str] = set()
    for n in manifest.nodes:
        if not isinstance(n, FeatureNode) or not feature_node_field_types_ok(n):
            raise ValueError(f"feature node has invalid field types: {n!r}")
        if n.feature_id in seen:
            raise ValueError(f"duplicate feature_id: {n.feature_id!r}")
        seen.add(n.feature_id)
        invariant_errors = feature_node_invariant_errors(
            kind=n.kind,
            op=n.op,
            parents=n.parents,
            scope=n.scope,
            universe_id=n.universe_id,
            window=n.window,
        )
        if invariant_errors:
            raise ValueError(
                f"feature {n.feature_id!r}: {invariant_errors[0]}"
            )
    nodes = {n.feature_id: n.model_dump(by_alias=True) for n in manifest.nodes}
    parents: dict[str, list[str]] = {}
    children: dict[str, list[str]] = {nid: [] for nid in nodes}
    for nid, node in nodes.items():
        ps = list(node.get("parents") or [])
        for p in ps:
            if p not in nodes:
                raise ValueError(f"feature {nid!r} references unknown parent {p!r}")
        parents[nid] = ps
        for p in ps:
            children[p].append(nid)

    # Kahn topological sort; a leftover set means a cycle (fail closed).
    indegree = {nid: len(ps) for nid, ps in parents.items()}
    queue: deque[str] = deque(sorted(n for n, d in indegree.items() if d == 0))
    topo: list[str] = []
    while queue:
        current = queue.popleft()
        topo.append(current)
        for child in sorted(children[current]):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(topo) != len(nodes):
        cyclic = sorted(set(nodes) - set(topo))
        raise ValueError(f"feature DAG contains a cycle involving {cyclic}")
    return FeatureGraph(nodes=nodes, parents=parents, children=children, topo_order=topo)


__all__ = ["FeatureGraph", "build_feature_graph"]
```

## `src/asoffence/core/models.py`

SHA-256: `31863b5c55acf6271bbc394b6f61c7433598a5567f668f5b396656ed0324bba0`

```python
"""Pydantic input models for AsOfFence (SPEC 1.0.0, PROJECT_BOOK section 10).

Fail-closed semantics:
- Every timestamp must be timezone-aware; naive datetimes are rejected.
- EXACT/PROXY facts require ``available_at``; UNKNOWN facts must not claim one.
- OBSERVED decisions require ``ingested_at`` on every fact they touch (checked
  at audit time in ``visibility``; the schema only records the requirement).
"""

from __future__ import annotations

import math
import numbers
import re
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticUndefined


class _AuditBaseModel(BaseModel):
    """Base for audit input models.

    An explicitly supplied ``PydanticUndefined`` sentinel must never
    be consumed as "field omitted" (which would substitute the
    default and erase evidence): reject it at construction and on
    assignment (FIX-R2 review round 24, P1-01).
    """

    @model_validator(mode="before")
    @classmethod
    def _reject_undefined(cls, data: object) -> object:
        if isinstance(data, dict):
            for key, value in data.items():
                if value is PydanticUndefined:
                    raise ValueError(
                        f"{cls.__name__}.{key} carries an undefined sentinel value"
                    )
        return data

    def __setattr__(self, name: str, value: object) -> None:
        if value is PydanticUndefined:
            raise ValueError(
                f"{type(self).__name__}.{name} cannot be set to an "
                "undefined sentinel value"
            )
        super().__setattr__(name, value)

RECORDS_SCHEMA = "asoffence.records/1"
DECISIONS_SCHEMA = "asoffence.decisions/1"
FEATURES_SCHEMA: Literal["asoffence.features/1"] = "asoffence.features/1"
LINEAGE_SCHEMA = "asoffence.lineage/1"
AGENT_ACCESS_SCHEMA = "asoffence.agent-access/1"
REPORT_SCHEMA = "asoffence.report/1"

SUPPORTED_OPS = frozenset(
    {
        "latest",
        "lag",
        "rolling_mean",
        "rolling_sum",
        "ratio",
        "cross_sectional_rank",
        "group_mean",
    }
)


class AvailabilityBasis(StrEnum):
    EXACT = "EXACT"
    PROXY = "PROXY"
    UNKNOWN = "UNKNOWN"


class EventTimeKind(StrEnum):
    OBSERVATION = "OBSERVATION"
    PREANNOUNCED_SCHEDULE = "PREANNOUNCED_SCHEDULE"
    UNKNOWN = "UNKNOWN"


class VisibilityMode(StrEnum):
    PUBLIC = "PUBLIC"
    OBSERVED = "OBSERVED"


class CutoffPolicy(StrEnum):
    STRICT_BEFORE = "strict_before"
    INCLUSIVE = "inclusive"


class Scope(StrEnum):
    SAME_ASSET = "same_asset"
    CROSS_ASSET = "cross_asset"


def _require_tz(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return value
    if value.tzinfo is None:
        raise ValueError(f"{field_name} must be timezone-aware (UTC); naive rejected")
    # Normalize to UTC (FIX-R2 review round 4, P1-01): Python compares
    # datetimes sharing one tzinfo object by wall clock, ignoring fold —
    # during a DST fallback, max(available_at, ingested_at) could pick
    # the earlier instant. After normalization every comparison is a
    # true UTC-instant comparison. Rebuild as a plain datetime so no
    # subclass precision or behavior leaks downstream (round 5, P1-01).
    utc = value.astimezone(UTC)
    return datetime(
        utc.year, utc.month, utc.day, utc.hour, utc.minute, utc.second,
        utc.microsecond, tzinfo=UTC,
    )


_FRACTION_RE = re.compile(r"[.,](\d+)")
# The accepted timestamp grammar (FIX-R2 review round 5, P1-02): one
# explicit ISO-8601 profile, enforced identically by the core validator
# and the oracle parser so raw-input parity cannot drift. Extended
# calendar date, T/t/space separator, optional seconds and fraction, and
# a mandatory offset designator (Z/z or ±HH:MM[:SS], ASCII only).
_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}"
    r"(:\d{2}([.,]\d+)?)?"
    r"([Zz]|[+-]\d{2}:\d{2})$"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _reject_submicrosecond(value: object) -> object:
    """Reject timestamps whose precision AsOfFence cannot represent.

    Comparisons run at microsecond precision. A timestamp like
    ``2025-02-13T20:00:00.000000001Z`` is strictly after a 20:00:00
    inclusive cutoff, but truncating it to microseconds would make it
    eligible — a false CLEAN (FIX-R2 review round 3, P1-04). Fractional
    digits beyond the sixth that are all zero are lossless and accepted;
    any nonzero digit there is rejected instead of truncated. Epoch
    numbers are rejected too: float64 cannot carry the precision the
    cutoff comparison needs. Timestamps are ISO-8601 strings (or
    ``datetime`` objects from typed readers).
    """
    if value is None:
        return value
    if isinstance(value, datetime):
        # Datetime subclasses can carry sub-microsecond precision
        # (pandas.Timestamp nanoseconds): reject it instead of letting
        # serialization or a µs-precision store truncate it and flip a
        # verdict (FIX-R2 review round 5, P1-01).
        if getattr(value, "nanosecond", 0):
            raise ValueError(
                "timestamp has sub-microsecond precision; AsOfFence "
                "compares at microsecond precision and rejects "
                "precision it cannot represent instead of truncating it"
            )
        return value
    if isinstance(value, str):
        # Enforce ISO-8601 datetime syntax before coercion (FIX-R2 review
        # round 4, P1-02): pydantic otherwise interprets numeric strings
        # as epoch timestamps — "1739476800000.000001" (epoch ms + 1ns)
        # would lose the nanosecond and land exactly on a cutoff.
        if not _ISO_DATETIME_RE.match(value):
            raise ValueError(
                "timestamp must be an ISO-8601 datetime string "
                "(epoch numbers, numeric strings, and date-only values "
                "are not accepted)"
            )
        match = _FRACTION_RE.search(value)
        if match is not None:
            fraction = match.group(1)
            if len(fraction) > 6 and any(c != "0" for c in fraction[6:]):
                raise ValueError(
                    "timestamp has sub-microsecond precision; AsOfFence "
                    "compares at microsecond precision and rejects "
                    "precision it cannot represent instead of truncating it"
                )
        return value
    raise ValueError(
        "timestamp must be an ISO-8601 string with at most microsecond "
        "precision (epoch numbers are not accepted)"
    )


PreciseDatetime = Annotated[datetime, BeforeValidator(_reject_submicrosecond)]


def _reject_non_iso_date(value: object) -> object:
    """Period dates use the same never-reinterpret rule as timestamps:
    ISO calendar-date strings or ``date`` objects only — epoch numbers
    and datetimes (whose time part would be silently dropped) are
    rejected (FIX-R2 review round 5)."""
    if value is None or type(value) is date:
        return value
    if isinstance(value, str) and _ISO_DATE_RE.match(value):
        return value
    raise ValueError(
        "period dates must be ISO-8601 calendar dates (YYYY-MM-DD); "
        "epoch numbers and datetimes are not accepted"
    )


IsoDate = Annotated[date, BeforeValidator(_reject_non_iso_date)]


def _coerce_value_losslessly(value: object) -> object:
    """Convert numeric scalars without losing information.

    Plain pydantic union coercion turned ``np.int64(2**53 + 1)`` into
    ``9007199254740992.0`` and ``Decimal`` into a rounded float (FIX-R2
    review round 6, P2-03). Integral types convert to ``int`` exactly,
    real types to ``float`` (float32 widens exactly), numpy booleans to
    ``bool``. Anything else (Decimal, complex, ...) is rejected: the
    exporter must convert explicitly instead of the auditor rounding
    silently.
    """
    if type(value) in (str, bool, int, float):
        return value
    if isinstance(value, bool):
        return bool(value)
    if type(value).__module__ == "numpy" and type(value).__name__ in ("bool_", "bool"):
        return bool(value)
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        # Accept only exactly representable reals: float(Fraction) and
        # float(np.longdouble) round silently (FIX-R2 review round 7,
        # P2-02). Cross-type equality is exact, so this check rejects
        # precisely the lossy conversions.
        try:
            converted = float(value)
        except OverflowError:
            raise ValueError(
                "fact value is not representable as a finite float; "
                "convert it explicitly before auditing"
            ) from None
        if converted != value:
            raise ValueError(
                "fact value would lose precision as a float; convert "
                "exact numeric types explicitly before auditing"
            )
        return converted
    raise ValueError(
        "fact value must be str/int/float/bool; convert Decimal and "
        "other numeric types explicitly before auditing"
    )


def fact_invariant_errors(
    *,
    availability_basis: AvailabilityBasis,
    available_at: datetime | None,
    event_time_kind: EventTimeKind,
    event_time: datetime | None,
    period_start: date | None,
    period_end: date | None,
) -> list[str]:
    """The FactRecord cross-field invariants, shared by construction
    (model validator) and the audit boundary (validate_bundle).

    One definition serves both so the two checks cannot diverge
    (FIX-R2 review round 8, P1-01: a hand-copied audit-boundary check
    missed the PREANNOUNCED_SCHEDULE invariant).
    """
    errors: list[str] = []
    if availability_basis in (
        AvailabilityBasis.EXACT,
        AvailabilityBasis.PROXY,
    ) and available_at is None:
        errors.append(
            f"available_at is required when availability_basis={availability_basis}"
        )
    if availability_basis is AvailabilityBasis.UNKNOWN and available_at is not None:
        errors.append(
            "UNKNOWN availability must not carry an available_at timestamp"
        )
    if event_time_kind is EventTimeKind.PREANNOUNCED_SCHEDULE and event_time is None:
        errors.append("event_time is required for PREANNOUNCED_SCHEDULE")
    if (
        period_start is not None
        and period_end is not None
        and period_start > period_end
    ):
        errors.append("period_start must be <= period_end")
    return errors


class FactRecord(_AuditBaseModel):
    """One source fact. Schema: asoffence.records/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    record_id: str = Field(min_length=1)
    asset_id: str = Field(min_length=1)
    field: str = Field(min_length=1)
    # Required scalar (FIX-R2 review round 4, P2-01): the schema requires
    # a value on every fact; a missing or nonfinite value is rejected
    # instead of silently auditing a fact with no payload.
    value: Annotated[str | float | int | bool, BeforeValidator(_coerce_value_losslessly)]
    event_time: PreciseDatetime | None = None
    event_time_kind: EventTimeKind = EventTimeKind.OBSERVATION
    period_start: IsoDate | None = None
    period_end: IsoDate | None = None
    available_at: PreciseDatetime | None = None
    ingested_at: PreciseDatetime | None = None
    availability_basis: AvailabilityBasis
    source_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    supersedes_id: str | None = None
    unit: str | None = None
    currency: str | None = None

    @field_validator("event_time", "available_at", "ingested_at")
    @classmethod
    def _tz_aware(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v, "timestamp")

    @field_validator("value")
    @classmethod
    def _value_finite(cls, v: str | float | int | bool) -> str | float | int | bool:
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError("fact value must be finite (NaN/infinity rejected)")
        return v

    @model_validator(mode="after")
    def _availability_consistent(self) -> FactRecord:
        errors = fact_invariant_errors(
            availability_basis=self.availability_basis,
            available_at=self.available_at,
            event_time_kind=self.event_time_kind,
            event_time=self.event_time,
            period_start=self.period_start,
            period_end=self.period_end,
        )
        if errors:
            raise ValueError(errors[0])
        return self


class Decision(_AuditBaseModel):
    """One decision point. Schema: asoffence.decisions/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    decision_id: str = Field(min_length=1)
    asset_id: str = Field(min_length=1)
    decision_time: PreciseDatetime
    visibility_mode: VisibilityMode = VisibilityMode.PUBLIC
    cutoff_policy: CutoffPolicy = CutoffPolicy.STRICT_BEFORE
    universe_id: str | None = None

    @field_validator("decision_time")
    @classmethod
    def _tz_aware(cls, v: datetime) -> datetime:
        result = _require_tz(v, "decision_time")
        assert result is not None
        return result


def feature_node_invariant_errors(
    *,
    kind: str,
    op: str | None,
    parents: list[str],
    scope: Scope,
    universe_id: str | None,
    window: int | None,
) -> list[str]:
    """The FeatureNode cross-field invariants, shared by construction
    (model validator), graph construction, and bundle validation."""
    errors: list[str] = []
    if kind == "feature" and (op is None or op not in SUPPORTED_OPS):
        errors.append(
            f"feature nodes require op in {sorted(SUPPORTED_OPS)}; got {op!r}"
        )
    if kind == "source" and parents:
        errors.append("source nodes must not declare parents")
    if scope is Scope.CROSS_ASSET and not universe_id:
        errors.append("cross_asset scope requires universe_id")
    if window is not None and window < 1:
        errors.append("window must be >= 1 when given")
    return errors


class FeatureNode(_AuditBaseModel):
    """One node of the declarative feature DAG. Schema: asoffence.features/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    feature_id: str = Field(min_length=1)
    kind: Literal["feature", "source"] = "feature"
    op: str | None = None
    parents: list[str] = Field(default_factory=list)
    scope: Scope = Scope.SAME_ASSET
    window: StrictInt | None = None
    universe_id: str | None = None

    @model_validator(mode="after")
    def _op_and_scope_consistent(self) -> FeatureNode:
        errors = feature_node_invariant_errors(
            kind=self.kind,
            op=self.op,
            parents=self.parents,
            scope=self.scope,
            universe_id=self.universe_id,
            window=self.window,
        )
        if errors:
            raise ValueError(errors[0])
        return self


class FeatureManifest(_AuditBaseModel):
    """Declarative feature DAG. Schema: asoffence.features/1."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, validate_assignment=True)

    schema_: Literal["asoffence.features/1"] = Field(
        default=FEATURES_SCHEMA, alias="schema"
    )
    nodes: list[FeatureNode] = Field(default_factory=list)


class LineageRow(_AuditBaseModel):
    """One actual-lineage edge. Schema: asoffence.lineage/1.

    ``source_node_id`` (FIX-R2, additive optional column) binds the row to
    one concrete DAG source node. It is required whenever two reachable
    source nodes provide the record's field (e.g. ``vendor_a.eps`` and
    ``vendor_b.eps``): without it the row cannot prove which dependency
    branch it covers and the audit reports LINEAGE_SOURCE_UNRESOLVED
    instead of guessing. When exactly one reachable source node provides
    the field, the binding is inferred and the column may be omitted.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    decision_id: str = Field(min_length=1)
    feature_id: str = Field(min_length=1)
    source_record_id: str = Field(min_length=1)
    consumer_asset_id: str = Field(min_length=1)
    dependency_role: str = Field(min_length=1)
    source_node_id: str | None = Field(default=None, min_length=1)


class AgentAccess(_AuditBaseModel):
    """One agent tool call. Schema: asoffence.agent-access/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    decision_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    requested_at: PreciseDatetime
    returned_at: PreciseDatetime
    requested_window_start: PreciseDatetime | None = None
    requested_window_end: PreciseDatetime | None = None
    record_ids: list[str] = Field(default_factory=list)

    @field_validator(
        "requested_at", "returned_at", "requested_window_start", "requested_window_end"
    )
    @classmethod
    def _tz_aware(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v, "timestamp")

    @model_validator(mode="after")
    def _window_consistent(self) -> AgentAccess:
        # FIX-T013 F-05: a requested window whose start is after its end is
        # nonsense input; reject it at the boundary instead of auditing
        # against a window that can never be satisfied.
        if (
            self.requested_window_start is not None
            and self.requested_window_end is not None
            and self.requested_window_start > self.requested_window_end
        ):
            raise ValueError(
                "requested_window_start must be <= requested_window_end"
            )
        # FIX-R2 review round 4, P1-05: a response cannot precede its
        # request. Contradictory chronology is rejected at the boundary
        # instead of certifying a decision CLEAN.
        if self.requested_at > self.returned_at:
            raise ValueError(
                "requested_at must be <= returned_at "
                "(impossible agent chronology)"
            )
        return self


class Bundle(_AuditBaseModel):
    """A complete audit input bundle."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    facts: list[FactRecord] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    manifest: FeatureManifest = Field(default_factory=FeatureManifest)
    lineage: list[LineageRow] = Field(default_factory=list)
    agent_accesses: list[AgentAccess] = Field(default_factory=list)
    universe_members: dict[str, list[str]] = Field(default_factory=dict)



def _is_id(value: object) -> bool:
    return type(value) is str and len(value) >= 1


def _is_utc_instant(value: object) -> bool:
    # Model validators store plain UTC datetimes; anything else (a
    # ZoneInfo fold, a datetime subclass) must be rebuilt so instant
    # comparisons never see wall-clock semantics.
    return type(value) is datetime and value.tzinfo is UTC


def fact_field_types_ok(fact: FactRecord) -> bool:
    """Runtime field-type contract for a FactRecord instance.

    Tolerates deleted attributes: a malformed instance reports
    False instead of raising.
    """
    try:
        return (
            isinstance(fact.availability_basis, AvailabilityBasis)
            and isinstance(fact.event_time_kind, EventTimeKind)
            and type(fact.value) in (str, int, float, bool)
            and (type(fact.value) is not float or math.isfinite(fact.value))
            and (type(fact.record_id) is str and fact.record_id != "")
            and (type(fact.asset_id) is str and fact.asset_id != "")
            and (type(fact.field) is str and fact.field != "")
            and (type(fact.source_id) is str and fact.source_id != "")
            and (type(fact.revision_id) is str and fact.revision_id != "")
            and (fact.event_time is None or _is_utc_instant(fact.event_time))
            and (fact.available_at is None or _is_utc_instant(fact.available_at))
            and (fact.ingested_at is None or _is_utc_instant(fact.ingested_at))
            and (fact.period_start is None or type(fact.period_start) is date)
            and (fact.period_end is None or type(fact.period_end) is date)
            and (
                fact.supersedes_id is None
                or (type(fact.supersedes_id) is str and fact.supersedes_id != "")
            )
            and (fact.unit is None or type(fact.unit) is str)
            and (fact.currency is None or type(fact.currency) is str)
        )
    except AttributeError:
        return False


def decision_field_types_ok(decision: Decision) -> bool:
    try:
        return (
            isinstance(decision.visibility_mode, VisibilityMode)
            and isinstance(decision.cutoff_policy, CutoffPolicy)
            and _is_utc_instant(decision.decision_time)
            and (type(decision.decision_id) is str and decision.decision_id != "")
            and (type(decision.asset_id) is str and decision.asset_id != "")
            and (decision.universe_id is None or type(decision.universe_id) is str)
        )
    except AttributeError:
        return False


def lineage_field_types_ok(row: LineageRow) -> bool:
    try:
        return (
            (type(row.decision_id) is str and row.decision_id != "")
            and (type(row.feature_id) is str and row.feature_id != "")
            and (type(row.source_record_id) is str and row.source_record_id != "")
            and (type(row.consumer_asset_id) is str and row.consumer_asset_id != "")
            and (type(row.dependency_role) is str and row.dependency_role != "")
            and (
                row.source_node_id is None
                or (type(row.source_node_id) is str and row.source_node_id != "")
            )
        )
    except AttributeError:
        return False


def feature_node_field_types_ok(node: FeatureNode) -> bool:
    try:
        return (
            (type(node.feature_id) is str and node.feature_id != "")
            and node.kind in ("feature", "source")
            and (node.op is None or type(node.op) is str)
            and type(node.parents) is list
            and all(type(parent) is str for parent in node.parents)
            and isinstance(node.scope, Scope)
            and (node.window is None or type(node.window) is int)
            and (node.universe_id is None or type(node.universe_id) is str)
        )
    except AttributeError:
        return False


def agent_access_field_types_ok(access: AgentAccess) -> bool:
    try:
        return (
            (type(access.decision_id) is str and access.decision_id != "")
            and (type(access.agent_id) is str and access.agent_id != "")
            and (type(access.tool_name) is str and access.tool_name != "")
            and (type(access.source_id) is str and access.source_id != "")
            and _is_utc_instant(access.requested_at)
            and _is_utc_instant(access.returned_at)
            and (
                access.requested_window_start is None
                or _is_utc_instant(access.requested_window_start)
            )
            and (
                access.requested_window_end is None
                or _is_utc_instant(access.requested_window_end)
            )
            and type(access.record_ids) is list
            and all(type(r) is str for r in access.record_ids)
        )
    except AttributeError:
        return False

__all__ = [
    "RECORDS_SCHEMA",
    "DECISIONS_SCHEMA",
    "FEATURES_SCHEMA",
    "LINEAGE_SCHEMA",
    "AGENT_ACCESS_SCHEMA",
    "REPORT_SCHEMA",
    "SUPPORTED_OPS",
    "AvailabilityBasis",
    "EventTimeKind",
    "VisibilityMode",
    "CutoffPolicy",
    "Scope",
    "FactRecord",
    "Decision",
    "FeatureNode",
    "FeatureManifest",
    "LineageRow",
    "AgentAccess",
    "Bundle",
]
```

## `src/asoffence/core/replay.py`

SHA-256: `51529ff3695d7613c1dec685b428a74864246bb5c026a1db27cf5b0937926ab7`

```python
"""Point-in-time replay orchestration (T005).

``replay_decision`` is the single entry point the CLI and UI share:
validate the bundle -> build the DAG -> resolve the DuckDB visible set ->
classify lineage + agent accesses -> aggregate the decision status.

``audit_bundle`` runs the same over every decision and returns a
``BundleResult`` the report writer consumes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from asoffence.core.classify import DecisionResult, aggregate_status, audit_lineage
from asoffence.core.graph import build_feature_graph
from asoffence.core.models import (
    Bundle,
)
from asoffence.core.validate import normalize_bundle, validate_bundle
from asoffence.core.visibility import VisibleCounter, resolve_visible_records


@dataclass
class BundleResult:
    decisions: list[DecisionResult] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    validation_warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.summary:
            self.summary = {
                "LEAK": sum(1 for d in self.decisions if d.status == "LEAK"),
                "CLEAN": sum(1 for d in self.decisions if d.status == "CLEAN"),
                "INDETERMINATE": sum(
                    1 for d in self.decisions if d.status == "INDETERMINATE"
                ),
                "REPLAY_ONLY": sum(
                    1 for d in self.decisions if d.status == "REPLAY_ONLY"
                ),
            }


def replay_decision(bundle: Bundle, decision_id: str) -> DecisionResult:
    """Replay one decision. Raises ValueError on an invalid bundle or DAG."""
    bundle = normalize_bundle(bundle)
    validation = validate_bundle(bundle)
    validation.raise_if_invalid()
    graph = build_feature_graph(bundle.manifest)
    # Normalize the caller-supplied selector: a str subclass with
    # custom equality must not select a different decision than the
    # one it names (FIX-R2 review round 17, P1-01).
    if not isinstance(decision_id, str):
        raise ValueError(f"unknown decision {decision_id!r}")
    selector = str.__str__(decision_id)
    decision = next(
        (d for d in bundle.decisions if d.decision_id == selector), None
    )
    if decision is None:
        raise ValueError(f"unknown decision {decision_id!r}")
    visible = resolve_visible_records(bundle.facts, decision)
    findings, reasons = audit_lineage(bundle, graph, decision)
    rows = [r for r in bundle.lineage if r.decision_id == decision.decision_id]
    status = aggregate_status(findings, reasons, bool(rows))
    return DecisionResult(
        decision_id=decision.decision_id,
        status=status,
        findings=findings,
        reasons=reasons,
        visible_record_count=len(visible),
    )


def audit_bundle(bundle: Bundle) -> BundleResult:
    """Replay every decision in the bundle."""
    bundle = normalize_bundle(bundle)
    validation = validate_bundle(bundle)
    validation.raise_if_invalid()
    graph = build_feature_graph(bundle.manifest)
    results: list[DecisionResult] = []
    # Pre-group lineage + accesses once: per-decision filtering would be O(D x E).
    lineage_by_decision: dict[str, list] = {}
    for row in bundle.lineage:
        lineage_by_decision.setdefault(row.decision_id, []).append(row)
    access_by_decision: dict[str, list] = {}
    for access in bundle.agent_accesses:
        access_by_decision.setdefault(access.decision_id, []).append(access)
    facts_by_id = {f.record_id: f for f in bundle.facts}
    counter = VisibleCounter(bundle.facts)
    for decision in bundle.decisions:
        visible_count = counter.count(decision)
        rows = lineage_by_decision.get(decision.decision_id, [])
        findings, reasons = audit_lineage(
            bundle,
            graph,
            decision,
            rows=rows,
            accesses=access_by_decision.get(decision.decision_id, []),
            facts=facts_by_id,
            _trusted=True,
        )
        status = aggregate_status(findings, reasons, bool(rows))
        results.append(
            DecisionResult(
                decision_id=decision.decision_id,
                status=status,
                findings=findings,
                reasons=reasons,
                visible_record_count=visible_count,
            )
        )
    return BundleResult(decisions=results, validation_warnings=validation.warnings)


def replay_all(bundle: Bundle) -> list[DecisionResult]:
    """Backwards-compatible alias for ``audit_bundle(...).decisions``."""
    return audit_bundle(bundle).decisions


__all__ = ["BundleResult", "replay_decision", "audit_bundle", "replay_all"]
```

## `src/asoffence/core/validate.py`

SHA-256: `68d82cd4ac2a22033c5d557b16b90bf6f51d80ce70386dc0fc68646b45f51efa`

```python
"""Cross-reference validation for an audit bundle (fail-closed).

Pydantic models (``models.py``) enforce per-record shape; this module enforces
bundle-level referential integrity:

- duplicate ``record_id`` / ``decision_id`` / ``feature_id`` are rejected;
- every lineage row must reference an existing decision, feature and record;
- every manifest parent must reference an existing node;
- every ``supersedes_id`` must reference an existing record;
- agent accesses must reference existing decisions;
- ``cross_asset`` nodes must name a universe (also enforced per-node).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import get_origin

from pydantic import BaseModel, TypeAdapter
from pydantic_core import PydanticUndefined

from asoffence.core.models import (
    FEATURES_SCHEMA,
    AgentAccess,
    AvailabilityBasis,
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
    agent_access_field_types_ok,
    decision_field_types_ok,
    fact_field_types_ok,
    fact_invariant_errors,
    feature_node_field_types_ok,
    feature_node_invariant_errors,
    lineage_field_types_ok,
)

_UNIVERSE_MEMBERS_ADAPTER = TypeAdapter(dict[str, list[str]])


def _base_input(item: BaseModel, model: type[BaseModel]) -> dict:
    """Field values read from live attributes, never from serialization.

    A subclass may declare ``Field(..., exclude=True)``; reconstructing
    from ``model_dump()`` would then silently drop that evidence and
    substitute defaults (FIX-R2 review round 9, P1-01).
    """
    missing = [name for name in model.model_fields if name not in item.__dict__]
    if missing:
        raise ValueError(
            f"{model.__name__} instance is missing declared attribute(s): "
            f"{missing}"
        )
    undefined = [
        name
        for name in model.model_fields
        if item.__dict__[name] is PydanticUndefined
    ]
    if undefined:
        raise ValueError(
            f"{model.__name__} instance carries undefined value(s) for: "
            f"{undefined}"
        )
    return {name: item.__dict__[name] for name in model.model_fields}


def _rebuild[ModelT: BaseModel](item: object, model: type[ModelT]) -> ModelT:
    if type(item) is dict:
        data = dict(item)
        if any(v is PydanticUndefined for v in data.values()):
            raise ValueError(
                f"{model.__name__} data carries an undefined sentinel value"
            )
    elif isinstance(item, model):
        data = _base_input(item, model)
    elif isinstance(item, BaseModel):
        raise ValueError(
            f"bundle collection element must be a {model.__name__}; "
            f"got {type(item).__name__}"
        )
    else:
        raise ValueError(
            f"bundle collection element must be a {model.__name__} or object; "
            f"got {type(item).__name__}"
        )
    # List-typed fields must hold concrete built-in lists: iterators
    # are consumed by the first audit, and list subclasses may
    # override iteration to drop stored elements. String values are
    # normalized to plain str so subclass equality/hashing cannot
    # reach identifier lookups.
    for name, field_info in model.model_fields.items():
        if name not in data:
            continue
        if get_origin(field_info.annotation) is list:
            if type(data[name]) is not list:
                raise ValueError(f"{model.__name__}.{name} must be a list")
            data[name] = [
                str.__str__(element) if isinstance(element, str) else element
                for element in data[name]
            ]
        elif isinstance(data[name], str) and type(data[name]) is not str:
            # str.__str__ reads the stored spelling without invoking
            # overridden __str__/__iter__ that could rewrite it.
            data[name] = str.__str__(data[name])
    return model.model_validate(data)


def _normalize[ModelT: BaseModel](
    items: object, model: type[ModelT], types_ok: Callable[[ModelT], bool]
) -> list:
    if type(items) is not list:
        raise ValueError(
            f"bundle collection must be a list; got {type(items).__name__}"
        )
    """Rebuild any item that is not a well-typed exact ``model`` instance.

    A subclass may relax a field type (e.g. ``visibility_mode: str``)
    and preserve values the base model would coerce or reject, and
    ``model_copy(update=...)`` can place wrong-typed values on an
    exact-type instance; both silently change audit semantics
    (FIX-R2 review rounds 8-9). Exact instances whose runtime field
    types check out pass through untouched (the fast path for large
    bundles); anything else is rebuilt through the base model from
    its live attributes.
    """
    return [
        item
        if type(item) is model and types_ok(item)
        else _rebuild(item, model)
        for item in items
    ]


def _reject_nonconcrete_containers(value: object, _depth: int = 0) -> None:
    """Reject iterators/tuples/other non-concrete containers in raw data.

    Pydantic would happily consume a one-shot iterator during
    reconstruction, making repeated audits disagree (FIX-R2 review
    round 22, P2-03). Concrete JSON-like values and model instances
    pass; everything else raises.
    """
    if _depth > 32:
        raise ValueError("bundle data nested too deeply")
    if value is None or type(value) in (str, int, float, bool):
        return
    if isinstance(value, Enum):
        return
    if isinstance(value, (datetime, date)):
        return
    if isinstance(value, BaseModel):
        for field_name in type(value).model_fields:
            if field_name not in value.__dict__:
                raise ValueError(
                    f"{type(value).__name__} instance is missing declared "
                    f"attribute {field_name!r}"
                )
            if value.__dict__[field_name] is PydanticUndefined:
                raise ValueError(
                    f"{type(value).__name__} instance carries an undefined "
                    f"value for {field_name!r}"
                )
        for field_value in value.__dict__.values():
            _reject_nonconcrete_containers(field_value, _depth + 1)
        return
    if type(value) is dict:
        for item in value.values():
            _reject_nonconcrete_containers(item, _depth + 1)
        return
    if type(value) is list:
        for item in value:
            _reject_nonconcrete_containers(item, _depth + 1)
        return
    raise ValueError(
        f"bundle data contains a non-concrete container: {type(value).__name__}"
    )


def normalize_bundle(bundle: Bundle) -> Bundle:
    """Re-run model validation on the mutable parts of the bundle.

    In-place collection mutation (``node.parents.append(...)``) and
    Pydantic's retention of a value rejected by a model validator can
    leave a live model in a state its validators would refuse
    (FIX-R2 review round 7, P1-01/P1-02). The audit boundary therefore
    revalidates the manifest, the agent accesses and the universe
    mapping from serialized copies (all carry cross-field/collection
    invariants and stay small), and normalizes any subclass instances
    in the fact/decision/lineage collections to their base models.
    Exact base-model instances pass through — revalidating 100k
    records would dominate audit time — and their cross-field
    invariants and references are re-checked in ``validate_bundle``
    through the shared invariant definitions; field-level assignment
    failures retain the previous valid value, so no other invalid
    state is reachable through the public API.
    """
    if not isinstance(bundle, Bundle):
        raise ValueError(
            f"bundle must be a Bundle; got {type(bundle).__name__}"
        )
    missing_fields = [
        name for name in Bundle.model_fields if name not in bundle.__dict__
    ]
    if missing_fields:
        raise ValueError(
            f"bundle is missing declared field(s): {missing_fields}"
        )
    if type(bundle) is not Bundle:
        bundle_data = _base_input(bundle, Bundle)
        _reject_nonconcrete_containers(bundle_data)
        for name in ("facts", "decisions", "lineage", "agent_accesses"):
            if type(bundle_data[name]) is not list:
                raise ValueError(f"bundle.{name} must be a list")
        bundle = Bundle.model_validate(bundle_data)
    manifest_obj = getattr(bundle, "manifest", None)
    if type(manifest_obj) is dict:
        manifest_data = dict(manifest_obj)
        nodes = manifest_data.get("nodes", [])
        if type(nodes) is not list:
            raise ValueError("manifest.nodes must be a list")
        manifest_data["nodes"] = [_rebuild(node, FeatureNode) for node in nodes]
        manifest = FeatureManifest.model_validate(manifest_data)
    elif isinstance(manifest_obj, BaseModel):
        manifest_input = _base_input(manifest_obj, FeatureManifest)
        nodes = manifest_input["nodes"]
        if type(nodes) is not list:
            raise ValueError("manifest.nodes must be a list")
        manifest_input["nodes"] = [_rebuild(node, FeatureNode) for node in nodes]
        manifest = FeatureManifest.model_validate(manifest_input)
    else:
        raise ValueError("bundle.manifest must be a feature manifest")
    if type(getattr(bundle, "agent_accesses", None)) is not list:
        raise ValueError("bundle.agent_accesses must be a list")
    accesses = [_rebuild(access, AgentAccess) for access in bundle.agent_accesses]
    if type(bundle.universe_members) is not dict or any(
        type(uid) is not str
        or type(members) is not list
        or not all(type(member) is str for member in members)
        for uid, members in bundle.universe_members.items()
    ):
        raise ValueError(
            "bundle.universe_members must map universe ids to lists of strings"
        )
    universe_members = _UNIVERSE_MEMBERS_ADAPTER.validate_python(
        bundle.universe_members
    )
    # Construct independently of the original instance metadata: a
    # damaged __pydantic_fields_set__ must not break normalization.
    return Bundle.model_validate(
        {
            "manifest": manifest,
            "agent_accesses": accesses,
            "universe_members": universe_members,
            "facts": _normalize(bundle.facts, FactRecord, fact_field_types_ok),
            "decisions": _normalize(
                bundle.decisions, Decision, decision_field_types_ok
            ),
            "lineage": _normalize(bundle.lineage, LineageRow, lineage_field_types_ok),
        }
    )



@dataclass
class ValidationResult:
    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def raise_if_invalid(self) -> None:
        if not self.is_valid:
            raise ValueError("bundle validation failed: " + "; ".join(self.errors))


def validate_bundle(bundle: Bundle) -> ValidationResult:
    """Validate referential integrity of a bundle. Never raises for bad data."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(bundle, Bundle):
        return ValidationResult(
            is_valid=False,
            errors=[f"bundle must be a Bundle; got {type(bundle).__name__}"],
            warnings=warnings,
        )
    missing_fields = [
        name for name in Bundle.model_fields if name not in bundle.__dict__
    ]
    if missing_fields:
        return ValidationResult(
            is_valid=False,
            errors=[f"bundle is missing declared field(s): {missing_fields}"],
            warnings=warnings,
        )

    # Field-type guards first (FIX-R2 review round 19, P2-03): copied
    # model instances can carry wrong-typed fields; report them as
    # validation errors instead of raising AttributeError/TypeError.
    for name in ("facts", "decisions", "lineage", "agent_accesses"):
        if type(getattr(bundle, name)) is not list:
            errors.append(f"bundle.{name} must be a list")
    if errors:
        return ValidationResult(is_valid=False, errors=errors, warnings=warnings)
    if not isinstance(bundle.manifest, FeatureManifest) or type(
        getattr(bundle.manifest, "nodes", None)
    ) is not list:
        errors.append("bundle.manifest must be a feature manifest")
        return ValidationResult(is_valid=False, errors=errors, warnings=warnings)
    if getattr(bundle.manifest, "schema_", None) != FEATURES_SCHEMA:
        errors.append(
            f"manifest schema must be {FEATURES_SCHEMA!r}; "
            f"got {getattr(bundle.manifest, 'schema_', None)!r}"
        )
    if type(bundle.universe_members) is not dict or any(
        type(uid) is not str
        or type(members) is not list
        or not all(type(m) is str for m in members)
        for uid, members in bundle.universe_members.items()
    ):
        errors.append(
            "bundle.universe_members must map universe ids to lists of strings"
        )

    # Only type-sane items participate in reference checks below;
    # malformed items are reported and excluded so no hashing,
    # iteration or comparison ever touches a wrong-typed value.
    sane_facts: list[FactRecord] = []
    for index, fact in enumerate(bundle.facts):
        if not isinstance(fact, FactRecord) or not fact_field_types_ok(fact):
            errors.append(f"fact at index {index} has invalid field types")
        else:
            sane_facts.append(fact)
    sane_decisions: list[Decision] = []
    for index, decision in enumerate(bundle.decisions):
        if not isinstance(decision, Decision) or not decision_field_types_ok(decision):
            errors.append(f"decision at index {index} has invalid field types")
        else:
            sane_decisions.append(decision)
    sane_rows: list[LineageRow] = []
    for index, row in enumerate(bundle.lineage):
        if not isinstance(row, LineageRow) or not lineage_field_types_ok(row):
            errors.append(f"lineage row at index {index} has invalid field types")
        else:
            sane_rows.append(row)
    sane_accesses: list[AgentAccess] = []
    for index, access in enumerate(bundle.agent_accesses):
        if not isinstance(access, AgentAccess) or not agent_access_field_types_ok(
            access
        ):
            errors.append(f"agent access at index {index} has invalid field types")
        else:
            sane_accesses.append(access)
            if access.requested_at > access.returned_at:
                errors.append(
                    "agent access requested_at must be <= returned_at "
                    "(impossible agent chronology)"
                )
            if (
                access.requested_window_start is not None
                and access.requested_window_end is not None
                and access.requested_window_start > access.requested_window_end
            ):
                errors.append(
                    "agent access requested_window_start must be "
                    "<= requested_window_end"
                )
    sane_nodes: list[FeatureNode] = []
    for index, node in enumerate(bundle.manifest.nodes):
        if not isinstance(node, FeatureNode) or not feature_node_field_types_ok(node):
            errors.append(f"feature node at index {index} has invalid field types")
            continue
        sane_nodes.append(node)
        for message in feature_node_invariant_errors(
            kind=node.kind,
            op=node.op,
            parents=node.parents,
            scope=node.scope,
            universe_id=node.universe_id,
            window=node.window,
        ):
            errors.append(f"feature {node.feature_id!r}: {message}")

    record_ids = [f.record_id for f in sane_facts]
    dup_records = sorted(r for r, c in Counter(record_ids).items() if c > 1)
    if dup_records:
        errors.append(f"duplicate record_id(s): {dup_records}")

    decision_ids = [d.decision_id for d in sane_decisions]
    dup_decisions = sorted(d for d, c in Counter(decision_ids).items() if c > 1)
    if dup_decisions:
        errors.append(f"duplicate decision_id(s): {dup_decisions}")

    node_ids = [n.feature_id for n in sane_nodes]
    dup_nodes = sorted(n for n, c in Counter(node_ids).items() if c > 1)
    if dup_nodes:
        errors.append(f"duplicate feature_id(s): {dup_nodes}")

    record_set = set(record_ids)
    decision_set = set(decision_ids)
    node_set = set(node_ids)

    for node in sane_nodes:
        for parent in node.parents:
            if parent not in node_set:
                errors.append(
                    f"feature {node.feature_id!r} references unknown parent {parent!r}"
                )

    for fact in sane_facts:
        # Fact cross-field invariants via the shared definition
        # (FIX-R2 review rounds 7-8): a model-validator failure during
        # assignment retains the rejected value, so the audit boundary
        # re-checks them with the same function construction uses.
        for message in fact_invariant_errors(
            availability_basis=fact.availability_basis,
            available_at=fact.available_at,
            event_time_kind=fact.event_time_kind,
            event_time=fact.event_time,
            period_start=fact.period_start,
            period_end=fact.period_end,
        ):
            errors.append(f"record {fact.record_id!r}: {message}")
        if fact.supersedes_id is not None and fact.supersedes_id not in record_set:
            errors.append(
                f"record {fact.record_id!r} supersedes unknown record {fact.supersedes_id!r}"
            )
        if fact.supersedes_id == fact.record_id:
            errors.append(f"record {fact.record_id!r} supersedes itself")

    # Supersession cycles (FIX-R2 review round 6, P2-02): revision
    # chains must be acyclic — a cycle is inconsistent revision
    # metadata even when no single record supersedes itself.
    supersedes_of = {
        f.record_id: f.supersedes_id for f in sane_facts if f.supersedes_id
    }
    # Iterative chain walk (FIX-R2 review round 7, P1-03): a recursive
    # detector crashed with RecursionError on valid chains longer than
    # the interpreter stack. Each chain is followed with an explicit
    # path set; nodes on completed chains are memoised.
    completed: set[str] = set()
    for start in supersedes_of:
        if start in completed:
            continue
        path: set[str] = set()
        cur: str | None = start
        while cur is not None and cur in supersedes_of and cur not in completed:
            if cur in path:
                errors.append(
                    f"supersession cycle detected involving record {start!r}"
                )
                path = set()
                break
            path.add(cur)
            cur = supersedes_of[cur]
        completed |= path

    feature_set = {n.feature_id for n in sane_nodes if n.kind == "feature"}

    for row in sane_rows:
        if row.decision_id not in decision_set:
            errors.append(
                f"lineage row references unknown decision {row.decision_id!r}"
            )
        if row.feature_id not in node_set:
            errors.append(f"lineage row references unknown feature {row.feature_id!r}")
        elif row.feature_id not in feature_set:
            # FIX-R2 review P1-02: lineage endpoints are consuming
            # features; a source node cannot consume lineage. Without
            # this, a zero-feature manifest plus a source row would
            # audit vacuously.
            errors.append(
                f"lineage row references source node {row.feature_id!r}, not a feature"
            )
        if row.source_record_id not in record_set:
            errors.append(
                f"lineage row references unknown record {row.source_record_id!r}"
            )

    for access in sane_accesses:
        if access.decision_id not in decision_set:
            errors.append(
                f"agent access references unknown decision {access.decision_id!r}"
            )
        if not access.record_ids:
            warnings.append(
                f"agent access {access.agent_id}/{access.tool_name} for "
                f"{access.decision_id} has no record_ids (LINEAGE_INCOMPLETE)"
            )
        for rid in access.record_ids:
            if rid not in record_set:
                errors.append(f"agent access references unknown record {rid!r}")

    # PROXY timestamps are usable but must be flagged in every report.
    proxy_count = sum(
        1 for f in sane_facts if f.availability_basis is AvailabilityBasis.PROXY
    )
    if proxy_count:
        warnings.append(f"{proxy_count} fact(s) use PROXY availability timestamps")
    unknown_count = sum(
        1 for f in sane_facts if f.availability_basis is AvailabilityBasis.UNKNOWN
    )
    if unknown_count:
        warnings.append(f"{unknown_count} fact(s) have UNKNOWN availability")

    if not bundle.decisions:
        # An audit of zero decisions must never affirm CLEAN
        # (FIX-R2 review round 11, P1-02).
        errors.append("bundle contains no decisions to audit")

    if not bundle.lineage and bundle.decisions:
        warnings.append(
            "no actual lineage supplied: audit can only produce REPLAY_ONLY, never CLEAN"
        )

    return ValidationResult(is_valid=not errors, errors=errors, warnings=warnings)


__all__ = ["ValidationResult", "validate_bundle"]
```

## `src/asoffence/core/visibility.py`

SHA-256: `82c79ec0c25bd7940cb02227fe6e22383b403e33159643500af57fe77a2b93bf`

```python
"""Point-in-time visibility and replay (T005).

Effective availability (PROJECT_BOOK section 9.1):
- PUBLIC:   ``T_eff = available_at``
- OBSERVED: ``T_eff = max(available_at, ingested_at)``; a missing ``ingested_at``
  in OBSERVED mode means the record cannot be judged -> INDETERMINATE, never
  silently eligible.

Default cutoff policy ``strict_before``: eligible iff ``T_eff < decision_time``.
``inclusive`` allows ``T_eff == decision_time`` only when the caller has
explicit ordering evidence (the config records the choice; the engine does
not invent it).

The visible set is computed with DuckDB (the frozen stack) over an in-memory
table loaded via Arrow; the per-record eligibility used by the classifier is
the same rule in plain Python, and ``tests/unit/test_replay.py`` asserts the
two agree on every fixed case. Bulk audits count visible records with
``VisibleCounter`` (sorted effective times + bisect) instead of one DuckDB
query per decision.
"""

from __future__ import annotations

import bisect
from datetime import UTC, datetime

import duckdb

from asoffence.core.models import (
    AvailabilityBasis,
    CutoffPolicy,
    Decision,
    EventTimeKind,
    FactRecord,
    VisibilityMode,
    fact_field_types_ok,
    fact_invariant_errors,
)


def _check_fact(fact: FactRecord) -> None:
    """Reject wrong-typed fact fields at visibility entry points.

    Enum identity checks drive eligibility; a copied fact carrying a
    plain string basis would silently count as visible (FIX-R2
    review rounds 19-20).
    """
    if not isinstance(fact, FactRecord) or not fact_field_types_ok(fact):
        raise ValueError("fact has invalid field types")
    errors = fact_invariant_errors(
        availability_basis=fact.availability_basis,
        available_at=fact.available_at,
        event_time_kind=fact.event_time_kind,
        event_time=fact.event_time,
        period_start=fact.period_start,
        period_end=fact.period_end,
    )
    if errors:
        raise ValueError(errors[0])


def _check_decision(decision: Decision) -> None:
    """Reject wrong-typed decision fields at public entry points.

    Enum identity checks drive the visibility semantics; a copied
    decision carrying a plain string mode would silently select
    PUBLIC semantics (FIX-R2 review round 18, P2-01).
    """
    if not isinstance(getattr(decision, "visibility_mode", None), VisibilityMode):
        raise ValueError("decision.visibility_mode must be a VisibilityMode")
    if not isinstance(getattr(decision, "cutoff_policy", None), CutoffPolicy):
        raise ValueError("decision.cutoff_policy must be a CutoffPolicy")
    decision_time = getattr(decision, "decision_time", None)
    if type(decision_time) is not datetime or decision_time.tzinfo is not UTC:
        raise ValueError("decision.decision_time must be a plain UTC datetime")


def effective_available_at(fact: FactRecord, mode: VisibilityMode) -> datetime | None:
    """Effective availability, or None when it cannot be determined.

    Returns None when the basis is UNKNOWN, when ``available_at`` is absent in
    PUBLIC mode, or when ``ingested_at`` is absent in OBSERVED mode.
    """
    # Cheap semantic guard on the hot path; full field validation
    # happens once at the visibility entry points (counter/resolver).
    if not isinstance(
        getattr(fact, "availability_basis", None), AvailabilityBasis
    ) or not isinstance(getattr(fact, "event_time_kind", None), EventTimeKind):
        raise ValueError("fact has invalid field types")
    for name in ("event_time", "available_at", "ingested_at"):
        if not hasattr(fact, name):
            raise ValueError(f"fact is missing declared attribute {name!r}")
        value = getattr(fact, name)
        if value is not None and (type(value) is not datetime or value.tzinfo is not UTC):
            raise ValueError(f"fact.{name} must be a plain UTC datetime or None")
    if fact.availability_basis is AvailabilityBasis.UNKNOWN:
        return None
    if fact.available_at is None:
        return None
    if mode is VisibilityMode.OBSERVED:
        if fact.ingested_at is None:
            return None
        return max(fact.available_at, fact.ingested_at)
    return fact.available_at


def is_eligible(
    fact: FactRecord,
    decision_time: datetime,
    mode: VisibilityMode,
    policy: CutoffPolicy,
) -> bool | None:
    """True if visible at the decision, False if not, None if indeterminable."""
    eff = effective_available_at(fact, mode)
    if eff is None:
        return None
    if policy is CutoffPolicy.INCLUSIVE:
        return eff <= decision_time
    return eff < decision_time


def resolve_visible_records(
    facts: list[FactRecord],
    decision: Decision,
) -> set[str]:
    """Visible record ids at ``decision`` computed with DuckDB.

    A record is visible iff its effective time is before (strict) or at-or-before
    (inclusive) the decision time. UNKNOWN-basis rows and rows missing a needed
    timestamp are excluded here; the classifier reports them as
    UNKNOWN_AVAILABILITY instead of treating them as visible.
    """
    _check_decision(decision)
    with VisibleResolver(facts) as resolver:
        return resolver.visible_ids(decision)


class VisibleCounter:
    """Visible-record COUNTS via sorted effective times + bisect.

    Same eligibility rule as the DuckDB resolver (see module docstring);
    ``tests/unit/test_replay.py`` asserts ``count()`` equals
    ``len(resolve_visible_records(...))`` on every fixed case.
    """

    def __init__(self, facts: list[FactRecord]) -> None:
        facts = list(facts)
        for fact in facts:
            _check_fact(fact)
        self._public: list[datetime] = sorted(
            f.available_at
            for f in facts
            if f.availability_basis is not AvailabilityBasis.UNKNOWN
            and f.available_at is not None
        )
        self._observed: list[datetime] = sorted(
            max(f.available_at, f.ingested_at)  # type: ignore[arg-type]
            for f in facts
            if f.availability_basis is not AvailabilityBasis.UNKNOWN
            and f.available_at is not None
            and f.ingested_at is not None
        )

    def count(self, decision: Decision) -> int:
        _check_decision(decision)
        times = (
            self._observed
            if decision.visibility_mode is VisibilityMode.OBSERVED
            else self._public
        )
        if decision.cutoff_policy is CutoffPolicy.INCLUSIVE:
            return bisect.bisect_right(times, decision.decision_time)
        return bisect.bisect_left(times, decision.decision_time)


class VisibleResolver:
    """Reusable DuckDB visible-set resolver: loads the facts table once and
    answers many decisions against the same connection. Use it (via
    ``resolve_visible_records``) for single decisions and for the visible id
    SET; bulk audits use ``VisibleCounter`` for counts (see module docstring).
    """

    def __init__(self, facts: list[FactRecord]) -> None:
        facts = list(facts)
        for fact in facts:
            _check_fact(fact)
        self._con = duckdb.connect()
        try:
            import pyarrow as pa

            # Explicit timestamp types: an all-null column would otherwise
            # infer as null/INTEGER and break DuckDB comparisons.
            ts_type = pa.timestamp("us", tz="UTC")
            table = pa.table(
                {
                    "record_id": pa.array(
                        [f.record_id for f in facts], type=pa.string()
                    ),
                    "available_at": pa.array(
                        [f.available_at for f in facts], type=ts_type
                    ),
                    "ingested_at": pa.array(
                        [f.ingested_at for f in facts], type=ts_type
                    ),
                    "basis": pa.array(
                        [f.availability_basis.value for f in facts], type=pa.string()
                    ),
                }
            )
            self._con.register("facts_arrow", table)
            self._con.execute("CREATE TABLE facts AS SELECT * FROM facts_arrow")
        except ImportError:
            # Fallback (correct, slow): row-wise insert.
            self._con.execute(
                "CREATE TABLE facts("
                "record_id VARCHAR, available_at TIMESTAMP, ingested_at TIMESTAMP, "
                "basis VARCHAR)"
            )
            rows = [
                (
                    f.record_id,
                    f.available_at,
                    f.ingested_at,
                    f.availability_basis.value,
                )
                for f in facts
            ]
            self._con.executemany("INSERT INTO facts VALUES (?, ?, ?, ?)", rows)

    def __enter__(self) -> VisibleResolver:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._con.close()

    def _query(self, decision: Decision, select: str) -> list[tuple]:
        _check_decision(decision)
        mode = decision.visibility_mode
        policy = decision.cutoff_policy
        op = "<=" if policy is CutoffPolicy.INCLUSIVE else "<"
        if mode is VisibilityMode.OBSERVED:
            query = (
                f"SELECT {select} FROM facts WHERE basis <> 'UNKNOWN' "
                "AND available_at IS NOT NULL AND ingested_at IS NOT NULL "
                f"AND greatest(available_at, ingested_at) {op} ?"
            )
        else:
            query = (
                f"SELECT {select} FROM facts WHERE basis <> 'UNKNOWN' "
                f"AND available_at IS NOT NULL AND available_at {op} ?"
            )
        return self._con.execute(query, [decision.decision_time]).fetchall()

    def visible_ids(self, decision: Decision) -> set[str]:
        return {r[0] for r in self._query(decision, "record_id")}

    def visible_count(self, decision: Decision) -> int:
        return int(self._query(decision, "count(*)")[0][0])


def asof_select(
    facts: list[FactRecord],
    decision: Decision,
    asset_id: str,
    field: str,
) -> FactRecord | None:
    """Latest visible version of one (asset, field) at the decision time.

    Uses DuckDB ASOF-style ordering: among visible records, the one with the
    greatest EFFECTIVE time (``max(available_at, ingested_at)`` in OBSERVED
    mode, ``available_at`` in PUBLIC mode) wins; ties break by ``record_id``
    for determinism. Revisions are NOT collapsed by ``supersedes_id`` here —
    the caller sees the winning version and the classifier separately flags a
    lineage row that points at a later revision (LATE_REVISION).
    """
    if not isinstance(asset_id, str) or not isinstance(field, str):
        raise ValueError("asset_id and field must be strings")
    asset_id = str.__str__(asset_id)
    field = str.__str__(field)
    facts = list(facts)
    visible = resolve_visible_records(facts, decision)
    candidates = [
        f
        for f in facts
        if f.record_id in visible and f.asset_id == asset_id and f.field == field
    ]
    if not candidates:
        return None
    epoch = datetime.min.replace(tzinfo=UTC)
    candidates.sort(
        key=lambda f: (
            effective_available_at(f, decision.visibility_mode) or epoch,
            f.record_id,
        )
    )
    return candidates[-1]


__all__ = [
    "effective_available_at",
    "is_eligible",
    "resolve_visible_records",
    "VisibleResolver",
    "VisibleCounter",
    "asof_select",
]
```

## `src/asoffence/core/witness.py`

SHA-256: `66e78b1babe13c47660e8c9f0638b4c119cf1f2efca645e0ac6beab55a67c3dc`

```python
"""Shortest leak witness (T006).

The minimal witness is the fewest-edge BFS path from the target feature
through the manifest DAG to the bound source node of the violating record,
plus the record id itself. Ties break deterministically (lexicographic
neighbour order — see ``graph.FeatureGraph.shortest_path_to_node``).

Note on the plan §5.2 signature: ``find_minimal_witness(graph, finding)``
cannot recompute the path from a ``Finding`` alone because a finding does not
carry the record's source binding. This module therefore takes the explicit
``(feature_id, record_id, source_node_id)`` triple; ``classify`` resolves the
binding and passes it through. FIX-R2 (P1-R2-01) changed the third argument
from the record's field to its bound source node: a field-level BFS could
route a vendor_b record's witness through vendor_a's node, fabricating a
dependency path that never existed.
"""

from __future__ import annotations

from asoffence.core.graph import FeatureGraph


def _plain_id(value: str, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return str.__str__(value)


def find_minimal_witness(
    graph: FeatureGraph, feature_id: str, record_id: str, source_node_id: str
) -> list[str]:
    """Fewest-edge witness path from ``feature_id`` to ``record_id`` via
    the bound source node ``source_node_id``.

    Identifier arguments are normalized to plain strings first: a
    str subclass with custom equality/hashing must not reach graph
    lookups or the witness cache (FIX-R2 review round 18, P1-01).
    """
    feature_id = _plain_id(feature_id, "feature_id")
    record_id = _plain_id(record_id, "record_id")
    source_node_id = _plain_id(source_node_id, "source_node_id")
    return graph.shortest_path_to_node(feature_id, source_node_id) + [record_id]


__all__ = ["find_minimal_witness"]
```

## `src/asoffence/data/__init__.py`

SHA-256: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`

```python

```

## `src/asoffence/data/presets.py`

SHA-256: `5ae744e8ad0a6ff695540601fc546e61a1fe5e7a5799d082361c5c113662b9c9`

```python
"""Six synthetic demo presets AF-A..AF-F (T003).

Each preset is a complete :class:`Bundle` plus its expected verdict, built
directly from the Pydantic models (no test-code imports at runtime). The six
presets are the demo surface (CLI ``asoffence demo`` and the Streamlit UI);
the 60 fixed cases in ``tests/oracle/cases.py`` are the acceptance surface and
share the same archetypes and classification semantics.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from asoffence.core.models import (
    AgentAccess,
    AvailabilityBasis,
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
)

UTC = UTC
DECISION_TIME = datetime(2025, 2, 13, 20, 0, 0, tzinfo=UTC)

PRESET_SPECS: dict[str, tuple[str, str, str]] = {
    # preset: (violation class or CLEAN, title, expected_status)
    "AF-A": (
        "AVAILABILITY_AFTER_CUTOFF",
        "Earnings released after the decision",
        "LEAK",
    ),
    "AF-B": ("FUTURE_EVENT", "Future price bar referenced by a feature", "LEAK"),
    "AF-C": ("CROSS_ENTITY", "Another ticker's fundamentals leak in", "LEAK"),
    "AF-D": ("LATE_REVISION", "A later restatement overwrites history", "LEAK"),
    "AF-E": ("AGENT_WINDOW_MISMATCH", "Agent window runs past the decision", "LEAK"),
    "AF-F": ("CLEAN", "Everything visible before the cutoff", "CLEAN"),
}

PRESET_DESCRIPTIONS: dict[str, str] = {
    "AF-A": "Q4 EPS period ends 2024-12-31 but is only published 2025-02-14; "
    "the 2025-02-13 decision already uses it (AVAILABILITY_AFTER_CUTOFF).",
    "AF-B": "A close price whose event_time is after the decision is referenced, "
    "although its available_at predates the decision (FUTURE_EVENT).",
    "AF-C": "A same_asset feature consumes MSFT fundamentals inside an AAPL "
    "decision (CROSS_ENTITY).",
    "AF-D": "EPS revision v2 is published after the decision and supersedes v1, "
    "which was visible at decision time (LATE_REVISION).",
    "AF-E": "The fundamental analyst agent requests a window ending 2025-02-14, "
    "one day past the 2025-02-13 decision (AGENT_WINDOW_MISMATCH).",
    "AF-F": "All dependencies were available before the cutoff; same asset, "
    "no agent overrun (CLEAN).",
}


def _manifest() -> FeatureManifest:
    return FeatureManifest(
        nodes=[
            FeatureNode(feature_id="fundamentals.eps", kind="source"),
            FeatureNode(feature_id="market.close", kind="source"),
            FeatureNode(
                feature_id="eps_ttm",
                kind="feature",
                op="latest",
                parents=["fundamentals.eps"],
            ),
            FeatureNode(
                feature_id="pe_ttm",
                kind="feature",
                op="ratio",
                parents=["market.close", "eps_ttm"],
            ),
        ]
    )


def _close_record() -> FactRecord:
    return FactRecord(
        record_id="F-AAPL-CLOSE-AF",
        asset_id="AAPL",
        field="close",
        value=150.0,
        event_time=DECISION_TIME - timedelta(hours=9),
        available_at=DECISION_TIME - timedelta(hours=10),
        ingested_at=DECISION_TIME - timedelta(hours=9, minutes=59),
        availability_basis=AvailabilityBasis.EXACT,
        source_id="synthetic-sec",
        revision_id="1",
    )


def _eps_record(available_at: datetime, **overrides: Any) -> FactRecord:
    kwargs: dict = {
        "record_id": "F-AAPL-Q4-2024",
        "asset_id": "AAPL",
        "field": "eps",
        "value": 1.20,
        "event_time": datetime(2024, 12, 31, 0, 0, tzinfo=UTC),
        "available_at": available_at,
        "ingested_at": available_at + timedelta(minutes=1),
        "availability_basis": AvailabilityBasis.EXACT,
        "source_id": "synthetic-sec",
        "revision_id": "1",
    }
    kwargs.update(overrides)
    return FactRecord(**kwargs)


def _lineage(eps_id: str = "F-AAPL-Q4-2024") -> list[LineageRow]:
    did = "D-AAPL-2025-02-13"
    return [
        LineageRow(
            decision_id=did,
            feature_id="eps_ttm",
            source_record_id=eps_id,
            consumer_asset_id="AAPL",
            dependency_role="fundamental_input",
        ),
        LineageRow(
            decision_id=did,
            feature_id="pe_ttm",
            source_record_id=eps_id,
            consumer_asset_id="AAPL",
            dependency_role="transitive_input",
        ),
        LineageRow(
            decision_id=did,
            feature_id="pe_ttm",
            source_record_id="F-AAPL-CLOSE-AF",
            consumer_asset_id="AAPL",
            dependency_role="market_input",
        ),
    ]


def build_preset(preset_id: str) -> Bundle:
    """Build one preset bundle. Raises KeyError for unknown ids."""
    if preset_id not in PRESET_SPECS:
        raise KeyError(
            f"unknown preset {preset_id!r}; expected one of {sorted(PRESET_SPECS)}"
        )
    did = "D-AAPL-2025-02-13"
    decision = Decision(
        decision_id=did, asset_id="AAPL", decision_time=DECISION_TIME
    )
    facts: list[FactRecord] = [_close_record()]
    accesses: list[AgentAccess] = []
    eps_id = "F-AAPL-Q4-2024"

    if preset_id == "AF-A":
        facts.append(_eps_record(datetime(2025, 2, 14, 21, 5, tzinfo=UTC)))
    elif preset_id == "AF-B":
        # The close bar itself is in the future; pe_ttm consumes it directly.
        facts[0] = FactRecord(
            record_id="F-AAPL-CLOSE-AF",
            asset_id="AAPL",
            field="close",
            value=152.0,
            event_time=DECISION_TIME + timedelta(hours=2),
            available_at=DECISION_TIME - timedelta(hours=10),
            ingested_at=DECISION_TIME - timedelta(hours=9, minutes=59),
            availability_basis=AvailabilityBasis.EXACT,
            source_id="synthetic-sec",
            revision_id="1",
        )
        facts.append(_eps_record(DECISION_TIME - timedelta(hours=10)))
    elif preset_id == "AF-C":
        facts.append(
            _eps_record(
                DECISION_TIME - timedelta(hours=10),
                asset_id="MSFT",
                record_id="F-MSFT-Q4-2024",
                value=9.99,
            )
        )
        eps_id = "F-MSFT-Q4-2024"
    elif preset_id == "AF-D":
        facts.append(
            _eps_record(
                datetime(2024, 10, 31, 20, 10, tzinfo=UTC),
                record_id="F-AAPL-Q3-2024",
                value=1.05,
            )
        )
        facts.append(
            _eps_record(
                datetime(2025, 2, 14, 21, 5, tzinfo=UTC),
                revision_id="2",
                supersedes_id="F-AAPL-Q3-2024",
            )
        )
    elif preset_id == "AF-E":
        facts.append(_eps_record(DECISION_TIME - timedelta(hours=10)))
        accesses.append(
            AgentAccess(
                decision_id=did,
                agent_id="fundamental_analyst",
                tool_name="get_fundamentals",
                source_id="demo_vendor",
                requested_at=DECISION_TIME - timedelta(minutes=2),
                returned_at=DECISION_TIME - timedelta(minutes=1, seconds=58),
                requested_window_start=datetime(2024, 1, 1, tzinfo=UTC),
                requested_window_end=datetime(2025, 2, 14, tzinfo=UTC),
                record_ids=["F-AAPL-Q4-2024"],
            )
        )
    elif preset_id == "AF-F":
        facts.append(_eps_record(DECISION_TIME - timedelta(hours=10)))

    return Bundle(
        facts=facts,
        decisions=[decision],
        manifest=_manifest(),
        lineage=_lineage(eps_id),
        agent_accesses=accesses,
    )


def preset_expected_status(preset_id: str) -> str:
    return PRESET_SPECS[preset_id][2]


def preset_expected_classes(preset_id: str) -> list[str]:
    kind = PRESET_SPECS[preset_id][0]
    return [] if kind == "CLEAN" else [kind]


__all__ = [
    "PRESET_SPECS",
    "PRESET_DESCRIPTIONS",
    "build_preset",
    "preset_expected_status",
    "preset_expected_classes",
]
```

## `src/asoffence/io/__init__.py`

SHA-256: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`

```python

```

## `src/asoffence/io/common.py`

SHA-256: `5fd546b04f83820d437998be74f26db4683e1c49d471d82b8f9cb2baa0a14d6a`

```python
"""Shared input guards for local file importers (T008).

Local paths only, size/row caps, no code execution. See PROJECT_BOOK §14.
"""

from __future__ import annotations

from pathlib import Path

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_ROWS = 1_000_000
MAX_FIELD_CHARS = 100_000


def checked_path(path: str | Path) -> Path:
    text = str(path)
    if "://" in text:
        raise ValueError(f"remote paths are not supported: {text!r}")
    resolved = Path(text).expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f"input file does not exist: {text!r}")
    if resolved.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"input file exceeds {MAX_FILE_BYTES} bytes: {text!r}")
    return resolved


def no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    """json object_pairs_hook that rejects duplicate keys.

    Plain ``json.loads`` keeps the last occurrence of a repeated key,
    silently replacing earlier evidence (FIX-R2 review round 3, P1-02).
    Ambiguous input is rejected, never reinterpreted.
    """
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def parse_value(raw: str | None) -> str | float | int | bool | None:
    if raw is None or raw == "":
        return None
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def clean_row(row: dict) -> dict:
    """Normalize a raw CSV row without rewriting identity.

    Values are preserved verbatim: stripping would silently retarget an
    identifier such as ``" EA"`` onto a different record ``"EA"`` and
    could turn a LEAK into CLEAN (FIX-R2 review round 2, P1-01). A
    whitespace-only cell still counts as empty (dropped, so optional
    fields become None). Header names are stripped — they are schema
    field names, not identity. Padded non-identity values (enums,
    timestamps) are left for model validation to reject: padding is
    never silently reinterpreted.
    """
    cleaned: dict = {}
    for key, value in row.items():
        if key is None:
            raise ValueError("input row has a value without a header")
        key = key.strip()
        if isinstance(value, str):
            if len(value) > MAX_FIELD_CHARS:
                raise ValueError(f"field {key!r} exceeds {MAX_FIELD_CHARS} chars")
            if value.strip() == "":
                continue
        cleaned[key] = value
    return cleaned


__all__ = [
    "MAX_FILE_BYTES",
    "MAX_ROWS",
    "MAX_FIELD_CHARS",
    "checked_path",
    "parse_value",
    "clean_row",
    "no_duplicate_keys",
]
```

## `src/asoffence/io/csv_reader.py`

SHA-256: `7643cfc647c2b8b1dff5f73f10167796ec5f68d14580b1605fc6e0ad71c1ee0f`

```python
"""CSV readers (T008): facts, decisions, lineage."""

from __future__ import annotations

import csv
from pathlib import Path

from asoffence.core.models import Decision, FactRecord, LineageRow
from asoffence.io.common import MAX_ROWS, checked_path, clean_row, parse_value


def _read_csv_rows(path: str | Path) -> list[dict]:
    resolved = checked_path(path)
    with resolved.open(newline="", encoding="utf-8") as fh:
        # strict=True: an unterminated quoted field is a parse error, not
        # a licence to absorb subsequent rows into one value (FIX-R2
        # review round 3, P1-03). Correctly terminated multiline quoted
        # fields still parse.
        reader = csv.DictReader(fh, strict=True)
        try:
            fieldnames = reader.fieldnames
        except csv.Error as exc:
            raise ValueError(f"{resolved}: malformed CSV header: {exc}") from exc
        if fieldnames is None:
            raise ValueError(f"CSV has no header row: {resolved}")
        # Duplicate headers — exact or after whitespace normalization —
        # would silently overwrite earlier evidence (P1-01): reject.
        seen: dict[str, str] = {}
        for name in fieldnames:
            normalized = name.strip()
            if normalized in seen:
                raise ValueError(
                    f"CSV has duplicate header {name!r} "
                    f"(normalizes to {normalized!r}, already present as "
                    f"{seen[normalized]!r}): {resolved}"
                )
            seen[normalized] = name
        try:
            rows = list(reader)
        except csv.Error as exc:
            raise ValueError(f"{resolved}: malformed CSV: {exc}") from exc
        # Rectangular rows only (FIX-R2 review round 4, P1-03): a short
        # row shifts values into the wrong columns and silently
        # retargets evidence. DictReader marks missing trailing fields
        # with None (extra fields land under the None key, rejected in
        # clean_row). Optional columns are omitted from the header or
        # written as explicit empty cells.
        width = len(fieldnames)
        for lineno, row in enumerate(rows, start=2):
            if None in row.values():
                raise ValueError(
                    f"{resolved}:{lineno}: CSV row has fewer fields than "
                    f"the {width}-field header"
                )
    if len(rows) > MAX_ROWS:
        raise ValueError(f"CSV exceeds {MAX_ROWS} rows: {resolved}")
    return rows


def read_facts_csv(path: str | Path) -> list[FactRecord]:
    facts: list[FactRecord] = []
    for row in _read_csv_rows(path):
        data = clean_row(row)
        if "value" in data:
            data["value"] = parse_value(str(data["value"]))
        facts.append(FactRecord(**data))
    return facts


def read_decisions_csv(path: str | Path) -> list[Decision]:
    return [Decision(**clean_row(r)) for r in _read_csv_rows(path)]


def read_lineage_csv(path: str | Path) -> list[LineageRow]:
    return [LineageRow(**clean_row(r)) for r in _read_csv_rows(path)]


__all__ = ["read_facts_csv", "read_decisions_csv", "read_lineage_csv"]
```

## `src/asoffence/io/json_reader.py`

SHA-256: `4887a504ab915bd8553f44958a2abcf22c9576320b2f8572fb99ea4a405439e7`

```python
"""JSON / JSONL readers (T008): facts, decisions, lineage, agent accesses, manifest."""

from __future__ import annotations

import json
from pathlib import Path

from asoffence.core.models import (
    AgentAccess,
    Decision,
    FactRecord,
    FeatureManifest,
    LineageRow,
)
from asoffence.io.common import MAX_ROWS, checked_path, no_duplicate_keys


def _read_jsonl(path: str | Path) -> list[dict]:
    resolved = checked_path(path)
    objects: list[dict] = []
    with resolved.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line, object_pairs_hook=no_duplicate_keys)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{resolved}:{lineno}: invalid JSON: {exc}") from exc
            except ValueError as exc:
                raise ValueError(f"{resolved}:{lineno}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"{resolved}:{lineno}: expected a JSON object")
            objects.append(obj)
            if len(objects) > MAX_ROWS:
                raise ValueError(f"JSONL exceeds {MAX_ROWS} rows: {resolved}")
    return objects


def read_facts_jsonl(path: str | Path) -> list[FactRecord]:
    return [FactRecord(**obj) for obj in _read_jsonl(path)]


def read_decisions_jsonl(path: str | Path) -> list[Decision]:
    return [Decision(**obj) for obj in _read_jsonl(path)]


def read_lineage_jsonl(path: str | Path) -> list[LineageRow]:
    return [LineageRow(**obj) for obj in _read_jsonl(path)]


def read_accesses_jsonl(path: str | Path) -> list[AgentAccess]:
    return [AgentAccess(**obj) for obj in _read_jsonl(path)]


def read_features_json(path: str | Path) -> FeatureManifest:
    resolved = checked_path(path)
    try:
        data = json.loads(
            resolved.read_text(encoding="utf-8"),
            object_pairs_hook=no_duplicate_keys,
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"{resolved}: invalid JSON: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"{resolved}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{resolved}: features JSON must be an object")
    return FeatureManifest(**data)


__all__ = [
    "read_facts_jsonl",
    "read_decisions_jsonl",
    "read_lineage_jsonl",
    "read_accesses_jsonl",
    "read_features_json",
]
```

## `src/asoffence/io/lineage_reader.py`

SHA-256: `0e19cc8de66d05aaad7f121f3397b1affadd80864dae70723b1bf11ed5e74e64`

```python
"""Lineage reader (T008): dispatches CSV / JSONL by extension."""

from __future__ import annotations

from pathlib import Path

from asoffence.core.models import LineageRow
from asoffence.io.csv_reader import read_lineage_csv
from asoffence.io.json_reader import read_lineage_jsonl


def read_lineage(path: str | Path) -> list[LineageRow]:
    suffix = Path(str(path)).suffix.lower()
    if suffix == ".csv":
        return read_lineage_csv(path)
    if suffix == ".jsonl":
        return read_lineage_jsonl(path)
    raise ValueError(f"unsupported lineage format: {suffix!r}")


__all__ = ["read_lineage"]
```

## `src/asoffence/io/loaders.py`

SHA-256: `eb61d11c60cbeb93f32ae01d5e6ed1d1f566cf70429de51c7689f9ee6ef19ca7`

```python
"""Bundle loader (T008): composes the per-format readers by extension."""

from __future__ import annotations

import json
from pathlib import Path

from asoffence.core.models import Bundle
from asoffence.io.common import checked_path, no_duplicate_keys
from asoffence.io.csv_reader import read_decisions_csv, read_facts_csv
from asoffence.io.json_reader import (
    read_accesses_jsonl,
    read_decisions_jsonl,
    read_facts_jsonl,
    read_features_json,
)
from asoffence.io.lineage_reader import read_lineage
from asoffence.io.parquet_reader import read_facts_parquet


def load_bundle(
    facts_path: str | Path,
    decisions_path: str | Path,
    features_path: str | Path,
    lineage_path: str | Path | None = None,
    accesses_path: str | Path | None = None,
    universes_path: str | Path | None = None,
) -> Bundle:
    """Load a complete bundle from local files. Format by extension."""
    facts_suffix = Path(str(facts_path)).suffix.lower()
    if facts_suffix == ".parquet":
        facts = read_facts_parquet(facts_path)
    elif facts_suffix == ".jsonl":
        facts = read_facts_jsonl(facts_path)
    elif facts_suffix == ".csv":
        facts = read_facts_csv(facts_path)
    else:
        raise ValueError(f"unsupported facts format: {facts_suffix!r}")

    dec_suffix = Path(str(decisions_path)).suffix.lower()
    if dec_suffix == ".jsonl":
        decisions = read_decisions_jsonl(decisions_path)
    elif dec_suffix == ".csv":
        decisions = read_decisions_csv(decisions_path)
    else:
        raise ValueError(f"unsupported decisions format: {dec_suffix!r}")

    lineage = read_lineage(lineage_path) if lineage_path is not None else []
    accesses = read_accesses_jsonl(accesses_path) if accesses_path is not None else []
    universe_members = (
        json.loads(
            checked_path(universes_path).read_text(encoding="utf-8"),
            object_pairs_hook=no_duplicate_keys,
        )
        if universes_path is not None else {}
    )

    return Bundle(
        facts=facts,
        decisions=decisions,
        manifest=read_features_json(features_path),
        lineage=lineage,
        agent_accesses=accesses,
        universe_members=universe_members,
    )


__all__ = ["load_bundle"]
```

## `src/asoffence/io/parquet_reader.py`

SHA-256: `49a87a6eac2a2ec53b1581b27d1ab24930391fbb06f39f09e30878d16c435194`

```python
"""Parquet reader (T008): facts only (decisions/lineage are CSV or JSONL)."""

from __future__ import annotations

from pathlib import Path

from asoffence.core.models import FactRecord
from asoffence.io.common import MAX_ROWS, checked_path


def read_facts_parquet(path: str | Path) -> list[FactRecord]:
    import pyarrow.parquet as pq

    resolved = checked_path(path)
    table = pq.read_table(resolved)
    if table.num_rows > MAX_ROWS:
        raise ValueError(f"Parquet exceeds {MAX_ROWS} rows: {resolved}")
    # Nanosecond timestamps would be truncated to microseconds by the
    # Python conversion, silently moving availability earlier (FIX-R2
    # review round 3, P1-04): reject instead of truncating.
    import pyarrow as pa

    for field in table.schema:
        if pa.types.is_timestamp(field.type) and field.type.unit == "ns":
            raise ValueError(
                f"Parquet column {field.name!r} has nanosecond timestamp "
                "precision; AsOfFence compares at microsecond precision "
                "and rejects precision it cannot represent (cast the "
                "column to timestamp[us])"
            )
    facts: list[FactRecord] = []
    for row in table.to_pylist():
        data = {k: v for k, v in row.items() if v is not None}
        facts.append(FactRecord(**data))
    return facts


__all__ = ["read_facts_parquet"]
```

## `src/asoffence/io/report_writer.py`

SHA-256: `235a04000940705e6d1249487fcd13545c4d049d414b78ae2f6b35d4b1d6f6b1`

```python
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
```

## `src/asoffence/ui/__init__.py`

SHA-256: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`

```python

```

## `src/asoffence/ui/app.py`

SHA-256: `30830d1d11f7cb3281a554b9201d8a4045f669dee0f4461f77ae6ea46b189d77`

```python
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
```

## `src/asoffence/ui/dependency_graph.py`

SHA-256: `5ec989af7442ad24ccd3402f9f1d3e2c73ee6bb654244c733087ee73c61c7c5b`

```python
"""Dependency-graph figure (T009): feature DAG with the violation path highlighted.

Layout is deterministic: topological layers left-to-right (sources first),
nodes within a layer sorted by id. Violation edges (from a witness path) are
drawn thick red; everything else is thin grey. No edge is drawn that is not
declared in the manifest.
"""

from __future__ import annotations

import plotly.graph_objects as go

from asoffence.core.graph import FeatureGraph


def build_dependency_figure(
    graph: FeatureGraph, highlight_path: list[str] | None = None
) -> go.Figure:
    highlight = set(highlight_path or [])
    path = highlight_path or []
    highlight_edges = {(path[i], path[i + 1]) for i in range(len(path) - 1)}
    # Layer = longest path from a source (topo order guarantees parents first).
    layer: dict[str, int] = {}
    for node in graph.topo_order:
        parents = graph.parents.get(node, [])
        layer[node] = 0 if not parents else 1 + max(layer[p] for p in parents)
    by_layer: dict[int, list[str]] = {}
    for node, lvl in layer.items():
        by_layer.setdefault(lvl, []).append(node)
    pos: dict[str, tuple[float, float]] = {}
    for lvl, nodes in by_layer.items():
        for i, node in enumerate(sorted(nodes)):
            pos[node] = (float(lvl), -float(i))

    fig = go.Figure()
    for child, parents in graph.parents.items():
        for parent in parents:
            x0, y0 = pos[parent]
            x1, y1 = pos[child]
            is_hot = (parent, child) in highlight_edges
            fig.add_trace(
                go.Scatter(
                    x=[x0, x1],
                    y=[y0, y1],
                    mode="lines",
                    line={
                        "width": 4 if is_hot else 1,
                        "color": "#d62728" if is_hot else "#bbbbbb",
                    },
                    hoverinfo="none",
                    showlegend=False,
                )
            )
    for node, (x, y) in pos.items():
        kind = graph.nodes[node].get("kind", "feature")
        is_hot = node in highlight
        fig.add_trace(
            go.Scatter(
                x=[x],
                y=[y],
                mode="markers+text",
                marker={
                    "size": 22,
                    "color": (
                        "#d62728"
                        if is_hot
                        else ("#1f77b4" if kind == "source" else "#2ca02c")
                    ),
                    "line": {"width": 2, "color": "#ffffff"},
                },
                text=[node],
                textposition="top center",
                hovertext=f"{node} ({kind})",
                showlegend=False,
            )
        )
    fig.update_layout(
        title="Feature dependency graph (declared edges only)",
        xaxis={"showticklabels": False, "title": "dependency depth"},
        yaxis={"showticklabels": False},
        height=420,
        margin={"l": 20, "r": 20, "t": 60, "b": 40},
    )
    return fig


__all__ = ["build_dependency_figure"]
```

## `src/asoffence/ui/timeline.py`

SHA-256: `fda533ba95f4d4c34d4ce6f801490bf3463fe92c58916d1b7b33a67ac661f2e9`

```python
"""Timeline figure (T009): decision cutoff vs fact availability.

One horizontal lane per record: event_time (diamond), available_at (circle),
ingested_at (square, when present). The decision cutoff is a vertical line.
Records available after the cutoff are red; PROXY records have a dashed
outline; UNKNOWN records are shown in a separate grey lane at the bottom.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import plotly.graph_objects as go

from asoffence.core.models import Bundle, Decision


def _to_ms(dt: datetime) -> float:
    return dt.timestamp() * 1000


def build_timeline_figure(bundle: Bundle, decision: Decision) -> go.Figure:
    cutoff = decision.decision_time
    fig = go.Figure()
    rows: list[dict[str, Any]] = []
    unknown_rows: list[dict[str, Any]] = []
    for fact in bundle.facts:
        entry: dict[str, Any] = {
            "label": f"{fact.record_id} ({fact.field})",
            "available_at": fact.available_at,
            "ingested_at": fact.ingested_at,
            "event_time": fact.event_time,
            "basis": fact.availability_basis.value,
        }
        if fact.availability_basis.value == "UNKNOWN" or fact.available_at is None:
            unknown_rows.append(entry)
        else:
            rows.append(entry)
    rows.sort(key=lambda r: (r["available_at"], r["label"]))

    y = 0
    for entry in rows:
        late = entry["available_at"] >= cutoff
        color = "#d62728" if late else "#1f77b4"
        fig.add_trace(
            go.Scatter(
                x=[_to_ms(entry["available_at"])],
                y=[y],
                mode="markers",
                marker={
                    "size": 12,
                    "color": color,
                    "symbol": "circle",
                    "line": {
                        "width": 2,
                        "dash": "dash" if entry["basis"] == "PROXY" else "solid",
                        "color": "#ff7f0e" if entry["basis"] == "PROXY" else color,
                    },
                },
                name=entry["label"],
                hovertext=(
                    f"{entry['label']}<br>available_at={entry['available_at']}"
                    f"<br>basis={entry['basis']}"
                ),
                showlegend=False,
            )
        )
        if entry["event_time"] is not None:
            fig.add_trace(
                go.Scatter(
                    x=[_to_ms(entry["event_time"])],
                    y=[y],
                    mode="markers",
                    marker={"size": 9, "color": color, "symbol": "diamond"},
                    name=entry["label"] + " event",
                    hovertext=f"{entry['label']}<br>event_time={entry['event_time']}",
                    showlegend=False,
                )
            )
        if entry["ingested_at"] is not None:
            fig.add_trace(
                go.Scatter(
                    x=[_to_ms(entry["ingested_at"])],
                    y=[y],
                    mode="markers",
                    marker={"size": 9, "color": color, "symbol": "square"},
                    name=entry["label"] + " ingested",
                    hovertext=f"{entry['label']}<br>ingested_at={entry['ingested_at']}",
                    showlegend=False,
                )
            )
        y += 1
    for entry in unknown_rows:
        fig.add_trace(
            go.Scatter(
                x=[_to_ms(cutoff)],
                y=[y],
                mode="markers+text",
                marker={"size": 12, "color": "#7f7f7f", "symbol": "x"},
                text=[entry["label"] + " (UNKNOWN)"],
                textposition="middle right",
                name=entry["label"],
                hovertext=f"{entry['label']}<br>availability UNKNOWN",
                showlegend=False,
            )
        )
        y += 1

    fig.add_vline(
        x=_to_ms(cutoff),
        line_width=2,
        line_dash="solid",
        line_color="#000000",
        annotation_text=f"decision {decision.decision_id}",
        annotation_position="top",
    )
    fig.update_layout(
        title="Point-in-time timeline (UTC)",
        xaxis_title="time",
        yaxis={"showticklabels": False, "title": "records"},
        height=max(320, 90 * max(y, 1) + 80),
        margin={"l": 20, "r": 20, "t": 60, "b": 40},
    )
    return fig


__all__ = ["build_timeline_figure"]
```
