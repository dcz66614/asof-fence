"""Independent reference oracle (T003) — pure Python standard library only.

Deliberately imports NOTHING from ``asoffence``: it re-implements the frozen
classification semantics from ``cases.py``'s docstring on plain dicts, so a
shared bug in the main implementation cannot hide behind the oracle.

Semantics (see cases.py header for the frozen statement):
- PUBLIC effective time = available_at; OBSERVED = max(available_at, ingested_at).
- strict_before: eligible iff effective < decision_time.
  inclusive:    eligible iff effective <= decision_time.
- Row precedence: missing references, asset isolation (consumer and
  same-asset source isolation, cross-asset universe mismatch and
  membership), unknown availability, future event time, late revision,
  late availability. Asset-isolation findings are deterministic and are
  reported even when availability is UNKNOWN (FIX-R2 P2-R2-01); only the
  temporal checks require a determinable effective time.
- Future observations produce FUTURE_EVENT, future timestamps of unknown kind
  produce EVENT_TIME_KIND_UNKNOWN, and schedules use availability checks.
- Source binding (FIX-R2 P1-R2-01): a lineage row binds to one concrete
  source node — its ``source_node_id`` when that names a reachable source
  providing the record's field, else the unique reachable source providing
  the field. An explicit-but-invalid binding is LINEAGE_SOURCE_UNRESOLVED
  (judged before the empty-candidate case); no explicit binding and no
  reachable source for the field -> LINEAGE_FIELD_UNRESOLVED; sources
  exist but the row identifies none uniquely -> LINEAGE_SOURCE_UNRESOLVED.
  One record bound to two different source nodes within a decision is
  contradictory: all its rows become LINEAGE_SOURCE_UNRESOLVED. Branch
  coverage is per reachable source node: a covered feature needs a bound
  row for every source node it depends on. Lineage endpoints must be
  feature nodes; a source-node endpoint is MISSING_LINEAGE.
- Witness path: BFS from the lineage feature through manifest parents to
  the bound source node, then the record id — for every finding on the
  row, including UNKNOWN_AVAILABILITY. Unbound rows witness only
  [feature, record].
- Agent access: returned_at / window_end after the decision, or a returned
  record whose EFFECTIVE time is after returned_at (or the decision), is an
  AGENT_WINDOW_MISMATCH; a returned record with UNKNOWN basis (or no
  determinable effective time) is an INDETERMINATE reason, never CLEAN.
"""

from __future__ import annotations

import re
from collections import deque
from datetime import date, datetime

INDETERMINATE_CLASSES = {
    "UNKNOWN_AVAILABILITY",
    "MISSING_LINEAGE",
    "UNIVERSE_MISMATCH",
    "UNIVERSE_MEMBERSHIP_UNVERIFIED",
    "LINEAGE_FIELD_UNRESOLVED",
    "LINEAGE_SOURCE_UNRESOLVED",
    "EVENT_TIME_KIND_UNKNOWN",
}


_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}"
    r"(:\d{2}([.,]\d+)?)?"
    r"([Zz]|[+-]\d{2}:\d{2})$"
)


def _parse(ts: str | None) -> datetime | None:
    if ts is not None:
        # One explicit ISO-8601 grammar, identical to the core model
        # validator: numeric (epoch) strings, basic format, naive
        # timestamps, and non-ASCII offset signs are rejected, never
        # reinterpreted.
        if not _ISO_DATETIME_RE.match(ts):
            raise ValueError(
                "timestamp must be an ISO-8601 datetime string with an "
                "offset designator (epoch numbers are not accepted)"
            )
        # Offset components must be in range: fromisoformat normalizes
        # some out-of-range offsets (+00:60) instead of rejecting them.
        offset_match = re.search(r"([+-])(\d{2}):(\d{2})$", ts)
        if offset_match is not None:
            off_h, off_m = int(offset_match[2]), int(offset_match[3])
            if off_h > 23 or off_m > 59:
                raise ValueError("UTC offset components out of range")
        # Sub-microsecond precision must fail closed, never truncate:
        # a +1ns availability is strictly after an inclusive cutoff.
        for sep in (".", ","):
            if sep in ts:
                fraction = ""
                for ch in ts.split(sep, 1)[1]:
                    if ch.isdigit():
                        fraction += ch
                    else:
                        break
                if len(fraction) > 6 and any(c != "0" for c in fraction[6:]):
                    raise ValueError(
                        "timestamp has sub-microsecond precision; "
                        "rejected instead of truncated"
                    )
                break
    if ts is None:
        return None
    normalized = ts.replace("t", "T").replace(" ", "T").replace(",", ".")
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    return datetime.fromisoformat(normalized)


def _field_of_source_node(node_id: str) -> str:
    return node_id.rsplit(".", 1)[-1]


def _reachable_sources(
    parents: dict[str, list[str]], source_fields: dict[str, str], start: str
) -> set[str]:
    """All source node ids reachable from ``start`` (iterative DFS)."""
    found: set[str] = set()
    stack = [start]
    visited: set[str] = set()
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        if current in source_fields:
            found.add(current)
        stack.extend(parents.get(current, []))
    return found


def _bind_source(
    nodes: dict[str, dict],
    parents: dict[str, list[str]],
    source_fields: dict[str, str],
    fid: str,
    field: str,
    source_node_id: str | None,
) -> tuple[str | None, str | None, str]:
    """Resolve a row's source binding: (node_id, problem_class, detail)."""
    candidates = sorted(
        nid
        for nid in _reachable_sources(parents, source_fields, fid)
        if source_fields[nid] == field
    )
    # An explicit binding is judged before the empty-candidate case: a
    # supplied-but-invalid source_node_id is SOURCE_UNRESOLVED even when
    # the field has no reachable source here.
    if source_node_id is not None:
        if source_node_id in candidates:
            return source_node_id, None, ""
        named = nodes.get(source_node_id)
        if named is None:
            detail = (
                f"source_node_id {source_node_id!r} does not exist "
                "in the feature manifest"
            )
        elif named.get("kind") != "source":
            detail = f"source_node_id {source_node_id!r} is not a source node"
        elif source_fields[source_node_id] != field:
            detail = (
                f"source_node_id {source_node_id!r} provides field "
                f"{source_fields[source_node_id]!r}, not the record's "
                f"field {field!r}"
            )
        else:
            detail = (
                f"source_node_id {source_node_id!r} is not reachable "
                f"from feature {fid!r}"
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
            f"{field!r} (reachable sources: {', '.join(candidates)}); "
            "supply source_node_id"
        ),
    )


def _bfs_witness(
    parents: dict[str, list[str]],
    start: str,
    target_node: str,
) -> list[str]:
    """Shortest path (fewest edges) from ``start`` to the source node
    ``target_node``. Ties broken by node-id lexicographic order for
    determinism. Returns the node path (without the record id)."""
    queue: deque[list[str]] = deque([[start]])
    seen = {start}
    while queue:
        path = queue.popleft()
        node = path[-1]
        if node == target_node:
            return path
        neighbours = sorted(parents.get(node, []))
        for nxt in neighbours:
            if nxt not in seen:
                seen.add(nxt)
                queue.append(path + [nxt])
    return [start]


def _normalize_strings(value: object) -> object:
    """Convert str subclasses to plain str throughout the raw input.

    Subclass equality/hashing must not reach identifier lookups
    (FIX-R2 review round 14, P1-01); this mirrors the core audit
    boundary's normalization.
    """
    if isinstance(value, str):
        # str.__str__ preserves the stored spelling without invoking
        # overridden __str__/__iter__ methods.
        return str.__str__(value)
    if isinstance(value, dict):
        return {
            str.__str__(k) if isinstance(k, str) else k: _normalize_strings(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_normalize_strings(v) for v in value]
    return value


_SUPPORTED_OPS = {
    "latest",
    "lag",
    "rolling_mean",
    "rolling_sum",
    "ratio",
    "cross_sectional_rank",
    "group_mean",
}


def _validate_schema(bundle: dict) -> None:
    """Independent raw-schema validation mirroring the core models.

    Required fields, identifier types, collection shapes, enum
    membership, unknown-key rejection, and the models' cross-field
    invariants. Absent optional fields take their documented
    defaults; explicit nulls where the schema forbids them raise.
    """

    def fail(message: str) -> None:
        raise ValueError(message)

    def check_keys(row: dict, allowed: set[str], label: str) -> None:
        if not isinstance(row, dict):
            fail(f"{label} must be an object")
        unknown = set(row) - allowed
        if unknown:
            fail(f"{label} has unknown field(s): {sorted(unknown)}")

    def req_id(row: dict, key: str, label: str) -> None:
        value = row.get(key)
        if not isinstance(value, str) or not value:
            fail(f"{label}.{key} must be a non-empty string")

    def opt_id(row: dict, key: str, label: str) -> None:
        value = row.get(key)
        if value is not None and (not isinstance(value, str) or not value):
            fail(f"{label}.{key} must be a non-empty string or null")

    def req_list(value: object, label: str) -> list:
        if not isinstance(value, list):
            fail(f"{label} must be a list")
        return value

    if not isinstance(bundle, dict):
        fail("bundle must be an object")
    check_keys(
        bundle,
        {"facts", "decisions", "manifest", "lineage", "agent_accesses",
         "universe_members"},
        "bundle",
    )
    facts = req_list(bundle.get("facts", []), "facts")
    decisions = req_list(bundle.get("decisions", []), "decisions")
    lineage = req_list(bundle.get("lineage", []), "lineage")
    accesses = req_list(bundle.get("agent_accesses", []), "agent_accesses")
    manifest = bundle.get("manifest", {})
    if not isinstance(manifest, dict):
        fail("manifest must be an object")
    check_keys(manifest, {"schema", "schema_", "nodes"}, "manifest")
    if "schema" in manifest and "schema_" in manifest:
        fail("manifest schema given under both aliases")
    if "schema" in manifest or "schema_" in manifest:
        schema_value = manifest.get("schema", manifest.get("schema_"))
        if schema_value != "asoffence.features/1":
            fail(f"invalid manifest schema: {schema_value!r}")
    nodes = req_list(manifest.get("nodes", []), "manifest.nodes")
    universe_members = bundle.get("universe_members", {})
    if not isinstance(universe_members, dict):
        fail("universe_members must be an object")
    for uid, members in universe_members.items():
        if not isinstance(uid, str):
            fail("universe_members keys must be strings")
        if not isinstance(members, list) or not all(
            isinstance(m, str) for m in members
        ):
            fail(f"universe_members[{uid!r}] must be a list of strings")

    for f in facts:
        check_keys(
            f,
            {"record_id", "asset_id", "field", "value", "event_time",
             "event_time_kind", "period_start", "period_end",
             "available_at", "ingested_at", "availability_basis",
             "source_id", "revision_id", "supersedes_id", "unit",
             "currency"},
            "fact",
        )
        for key in ("record_id", "asset_id", "field", "source_id",
                    "revision_id"):
            req_id(f, key, "fact")
        if "value" not in f or f["value"] is None:
            fail("fact.value is required")
        value = f["value"]
        if isinstance(value, (bool, str, int)):
            pass
        elif isinstance(value, float):
            if value != value or value in (float("inf"), float("-inf")):
                fail("fact value must be finite")
        else:
            fail("fact value must be a string, number, or boolean scalar")
        basis = f.get("availability_basis")
        if basis not in ("EXACT", "PROXY", "UNKNOWN"):
            fail(f"invalid availability_basis: {basis!r}")
        kind = f.get("event_time_kind", "OBSERVATION")
        if kind not in ("OBSERVATION", "PREANNOUNCED_SCHEDULE", "UNKNOWN"):
            fail(f"invalid event_time_kind: {kind!r}")
        if basis in ("EXACT", "PROXY") and f.get("available_at") is None:
            fail(f"available_at is required when availability_basis={basis}")
        if basis == "UNKNOWN" and f.get("available_at") is not None:
            fail("UNKNOWN availability must not carry an available_at")
        if kind == "PREANNOUNCED_SCHEDULE" and f.get("event_time") is None:
            fail("event_time is required for PREANNOUNCED_SCHEDULE")
        opt_id(f, "supersedes_id", "fact")
        for key in ("unit", "currency"):
            if f.get(key) is not None and not isinstance(f[key], str):
                fail(f"fact.{key} must be a string or null")

    for d in decisions:
        check_keys(
            d,
            {"decision_id", "asset_id", "decision_time", "visibility_mode",
             "cutoff_policy", "universe_id"},
            "decision",
        )
        req_id(d, "decision_id", "decision")
        req_id(d, "asset_id", "decision")
        if d.get("decision_time") is None:
            fail("decision.decision_time is required")
        if d.get("visibility_mode", "PUBLIC") not in ("PUBLIC", "OBSERVED"):
            fail(f"invalid visibility_mode: {d.get('visibility_mode')!r}")
        if d.get("cutoff_policy", "strict_before") not in (
            "strict_before",
            "inclusive",
        ):
            fail(f"invalid cutoff_policy: {d.get('cutoff_policy')!r}")
        if d.get("universe_id") is not None and not isinstance(
            d["universe_id"], str
        ):
            fail("decision.universe_id must be a string or null")

    for n in nodes:
        check_keys(
            n,
            {"feature_id", "kind", "op", "parents", "scope", "window",
             "universe_id"},
            "feature node",
        )
        req_id(n, "feature_id", "feature node")
        kind = n.get("kind", "feature")
        if kind not in ("feature", "source"):
            fail(f"invalid feature kind: {kind!r}")
        if n.get("op") is not None and not isinstance(n["op"], str):
            fail("feature node.op must be a string or null")
        if kind == "feature" and n.get("op") not in _SUPPORTED_OPS:
            fail(f"feature nodes require a supported op; got {n.get('op')!r}")
        if n.get("universe_id") is not None and not isinstance(
            n["universe_id"], str
        ):
            fail("feature node.universe_id must be a string or null")
        parents = req_list(n.get("parents", []), "feature node.parents")
        if not all(isinstance(p, str) for p in parents):
            fail("feature node.parents must be strings")
        scope = n.get("scope", "same_asset")
        if scope not in ("same_asset", "cross_asset"):
            fail(f"invalid scope: {scope!r}")
        if scope == "cross_asset" and not n.get("universe_id"):
            fail("cross_asset scope requires universe_id")
        window = n.get("window")
        if window is not None and (type(window) is not int or window < 1):
            fail("window must be an integer >= 1 when given")

    for row in lineage:
        check_keys(
            row,
            {"decision_id", "feature_id", "source_record_id",
             "consumer_asset_id", "dependency_role", "source_node_id"},
            "lineage row",
        )
        for key in ("decision_id", "feature_id", "source_record_id",
                    "consumer_asset_id", "dependency_role"):
            req_id(row, key, "lineage row")
        opt_id(row, "source_node_id", "lineage row")

    for acc in accesses:
        check_keys(
            acc,
            {"decision_id", "agent_id", "tool_name", "source_id",
             "requested_at", "returned_at", "requested_window_start",
             "requested_window_end", "record_ids"},
            "agent access",
        )
        for key in ("decision_id", "agent_id", "tool_name", "source_id"):
            req_id(acc, key, "agent access")
        record_ids = req_list(acc.get("record_ids", []), "record_ids")
        if not all(isinstance(r, str) for r in record_ids):
            fail("record_ids must be strings")


def audit_bundle(bundle: dict) -> dict:
    """Audit one bundle dict. Returns {decisions: [...], summary: {...}}.

    Each decision entry: {decision_id, status, violations: [...], reasons: [...]}.
    A violation: {violation_class, record_id, feature_id, witness_path, detail}.
    """
    bundle = _normalize_strings(bundle)
    _validate_schema(bundle)
    if not bundle.get("decisions"):
        raise ValueError("bundle contains no decisions to audit")
    # Raw-input validation parity with the core models and
    # validate_bundle: identifiers are unique, references resolve,
    # enums are members, every supplied timestamp is parsed, period
    # dates are real calendar dates, and supersession chains are
    # acyclic. Invalid bundles raise instead of auditing CLEAN.
    def _unique_ids(rows: list[dict], key: str, label: str) -> None:
        seen: set[str] = set()
        for row in rows:
            if row[key] in seen:
                raise ValueError(f"duplicate {label}: {row[key]!r}")
            seen.add(row[key])

    _unique_ids(bundle.get("facts", []), "record_id", "record_id")
    _unique_ids(
        bundle.get("manifest", {}).get("nodes", []), "feature_id", "feature_id"
    )
    _unique_ids(bundle.get("decisions", []), "decision_id", "decision_id")
    facts = {f["record_id"]: f for f in bundle.get("facts", [])}
    for f in facts.values():
        if f.get("availability_basis") not in ("EXACT", "PROXY", "UNKNOWN"):
            raise ValueError(
                f"invalid availability_basis: {f.get('availability_basis')!r}"
            )
        if f.get("event_time_kind") not in (
            None,
            "OBSERVATION",
            "PREANNOUNCED_SCHEDULE",
            "UNKNOWN",
        ):
            raise ValueError(
                f"invalid event_time_kind: {f.get('event_time_kind')!r}"
            )
        for key in ("event_time", "available_at", "ingested_at"):
            _parse(f.get(key))
        parsed_periods = {}
        for key in ("period_start", "period_end"):
            value = f.get(key)
            if value is not None:
                if not (
                    isinstance(value, str)
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
                ):
                    raise ValueError(
                        "period dates must be ISO-8601 calendar dates "
                        "(YYYY-MM-DD)"
                    )
                parsed_periods[key] = date.fromisoformat(value)
        if (
            "period_start" in parsed_periods
            and "period_end" in parsed_periods
            and parsed_periods["period_start"] > parsed_periods["period_end"]
        ):
            raise ValueError("period_start must be <= period_end")
        supersedes = f.get("supersedes_id")
        if supersedes is not None and supersedes not in facts:
            raise ValueError(
                f"record {f['record_id']!r} supersedes unknown record "
                f"{supersedes!r}"
            )
    supersedes_of = {
        rid: f["supersedes_id"] for rid, f in facts.items() if f.get("supersedes_id")
    }
    for start in supersedes_of:
        seen: set[str] = set()
        cur: str | None = start
        while cur is not None and cur in supersedes_of:
            if cur in seen:
                raise ValueError(
                    f"supersession cycle detected involving record {start!r}"
                )
            seen.add(cur)
            cur = supersedes_of[cur]
    nodes = {n["feature_id"]: n for n in bundle.get("manifest", {}).get("nodes", [])}
    parents = {n["feature_id"]: list(n.get("parents", [])) for n in nodes.values()}
    # Manifest integrity: parents resolve, sources are parentless, and
    # the graph is acyclic — an unknown or cyclic parent must not make
    # a required dependency disappear.
    for node in nodes.values():
        if node.get("kind") == "source" and node.get("parents"):
            raise ValueError("source nodes must not declare parents")
        for parent in node.get("parents", []):
            if parent not in nodes:
                raise ValueError(
                    f"feature {node['feature_id']!r} references unknown "
                    f"parent {parent!r}"
                )
    _color: dict[str, int] = {}

    def _visit(node_id: str) -> None:
        stack = [(node_id, iter(parents.get(node_id, [])))]
        _color[node_id] = 1
        while stack:
            current, it = stack[-1]
            advanced = False
            for nxt in it:
                if _color.get(nxt) == 1:
                    raise ValueError(
                        f"feature graph cycle detected at {nxt!r}"
                    )
                if _color.get(nxt) != 2:
                    _color[nxt] = 1
                    stack.append((nxt, iter(parents.get(nxt, []))))
                    advanced = True
                    break
            if not advanced:
                _color[current] = 2
                stack.pop()

    for node_id in nodes:
        if _color.get(node_id) != 2:
            _visit(node_id)
    decision_ids = {d["decision_id"] for d in bundle.get("decisions", [])}
    for dec in bundle.get("decisions", []):
        if dec.get("visibility_mode", "PUBLIC") not in ("PUBLIC", "OBSERVED"):
            raise ValueError(
                f"invalid visibility_mode: {dec.get('visibility_mode')!r}"
            )
        if dec.get("cutoff_policy", "strict_before") not in (
            "strict_before",
            "inclusive",
        ):
            raise ValueError(
                f"invalid cutoff_policy: {dec.get('cutoff_policy')!r}"
            )
        _parse(dec["decision_time"])
        for fid in dec.get("feature_ids", []):
            if fid not in nodes:
                raise ValueError(
                    f"decision {dec['decision_id']!r} references unknown "
                    f"feature {fid!r}"
                )
    for row in bundle.get("lineage", []):
        if row["decision_id"] not in decision_ids:
            raise ValueError(
                f"lineage references unknown decision {row['decision_id']!r}"
            )
        if row["feature_id"] not in nodes:
            raise ValueError(
                f"lineage references unknown feature {row['feature_id']!r}"
            )
        if row["source_record_id"] not in facts:
            raise ValueError(
                f"lineage references unknown record {row['source_record_id']!r}"
            )
    for acc in bundle.get("agent_accesses", []):
        if acc["decision_id"] not in decision_ids:
            raise ValueError(
                f"agent access references unknown decision "
                f"{acc['decision_id']!r}"
            )
        if acc.get("requested_at") is None or acc.get("returned_at") is None:
            raise ValueError(
                "agent accesses require requested_at and returned_at"
            )
        for key in (
            "requested_at",
            "returned_at",
            "requested_window_start",
            "requested_window_end",
        ):
            _parse(acc.get(key))
        for rid in acc.get("record_ids", []):
            if rid not in facts:
                raise ValueError(
                    f"agent access returned unknown record {rid!r}"
                )
    source_fields = {
        n["feature_id"]: _field_of_source_node(n["feature_id"])
        for n in nodes.values()
        if n.get("kind") == "source"
    }
    universe_members = bundle.get("universe_members", {})
    lineage_by_decision: dict[str, list[dict]] = {}
    for row in bundle.get("lineage", []):
        lineage_by_decision.setdefault(row["decision_id"], []).append(row)
    access_by_decision: dict[str, list[dict]] = {}
    for acc in bundle.get("agent_accesses", []):
        access_by_decision.setdefault(acc["decision_id"], []).append(acc)

    results = []
    for dec in bundle.get("decisions", []):
        did = dec["decision_id"]
        decision_time = _parse(dec["decision_time"])
        assert decision_time is not None
        mode = dec.get("visibility_mode", "PUBLIC")
        policy = dec.get("cutoff_policy", "strict_before")
        violations: list[dict] = []
        reasons: list[str] = []

        def effective(fact: dict, mode: str = mode) -> datetime | None:
            avail = _parse(fact.get("available_at"))
            if avail is None:
                # UNKNOWN availability stays undeterminable in both modes;
                # ingestion alone never substitutes for availability.
                return None
            if mode == "OBSERVED":
                ing = _parse(fact.get("ingested_at"))
                if ing is None:
                    return None
                return max(avail, ing)
            return avail

        def is_late(
            eff: datetime, policy: str = policy, cutoff: datetime = decision_time
        ) -> bool:
            if policy == "inclusive":
                return eff > cutoff
            return eff >= cutoff

        rows = lineage_by_decision.get(did, [])
        # Resolve every row's source binding once for this decision, then
        # demote contradictions: one record bound to two different source
        # nodes within a decision cannot prove either branch.
        bindings: list[tuple[str | None, str | None, str]] = []
        nodes_by_record: dict[str, set[str]] = {}
        for row in rows:
            fact = facts.get(row["source_record_id"])
            if fact is None or row["feature_id"] not in nodes:
                bindings.append((None, None, ""))
                continue
            binding = _bind_source(
                nodes, parents, source_fields, row["feature_id"],
                fact.get("field", ""), row.get("source_node_id"),
            )
            bindings.append(binding)
            if binding[0] is not None:
                nodes_by_record.setdefault(row["source_record_id"], set()).add(binding[0])
        bindings = [
            (
                None,
                "LINEAGE_SOURCE_UNRESOLVED",
                f"record is bound to multiple source nodes "
                f"({', '.join(sorted(nodes_by_record[row['source_record_id']]))}) "
                "within this decision; contradictory lineage",
            )
            if binding != (None, None, "")
            and len(nodes_by_record.get(row["source_record_id"], ())) > 1
            else binding
            for row, binding in zip(rows, bindings, strict=True)
        ]
        # (b) declared features with no lineage evidence for this decision
        covered_features = {r["feature_id"] for r in rows}
        if rows:
            for fid, node in nodes.items():
                if node.get("kind", "feature") == "feature" and fid not in covered_features:
                    violations.append(
                        {
                            "violation_class": "MISSING_LINEAGE",
                            "record_id": None,
                            "feature_id": fid,
                            "witness_path": [fid],
                            "detail": "feature has no lineage row for this decision",
                        }
                    )
                    reasons.append(f"MISSING_LINEAGE:{fid}")

            # Branch coverage per reachable source NODE (FIX-R2 P1-R2-01):
            # only rows that bind to a concrete source node cover it.
            bound_by_feature: dict[str, set[str]] = {}
            for row, binding in zip(rows, bindings, strict=True):
                if binding[0] is not None:
                    bound_by_feature.setdefault(row["feature_id"], set()).add(binding[0])
            for fid, node in nodes.items():
                if node.get("kind", "feature") != "feature" or fid not in covered_features:
                    continue
                reachable = _reachable_sources(parents, source_fields, fid)
                for nid in sorted(reachable - bound_by_feature.get(fid, set())):
                    violations.append(
                        {
                            "violation_class": "MISSING_LINEAGE",
                            "record_id": None,
                            "feature_id": fid,
                            "witness_path": [fid],
                            "detail": (
                                f"feature dependency branch '{nid}' has no lineage "
                                "source record for this decision"
                            ),
                        }
                    )
                    reasons.append(f"MISSING_LINEAGE:{fid}:{nid}")

        for row, binding in zip(rows, bindings, strict=True):
            fid = row["feature_id"]
            rid = row["source_record_id"]
            node = nodes.get(fid)
            fact = facts.get(rid)
            if fact is None or node is None:
                violations.append(
                    {
                        "violation_class": "MISSING_LINEAGE",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": [fid, rid],
                        "detail": (
                            "lineage references a record that does not exist"
                            if fact is None else "lineage references a feature that does not exist"
                        ),
                    }
                )
                reasons.append(f"MISSING_LINEAGE:{rid}")
                continue
            if node.get("kind", "feature") != "feature":
                # Lineage endpoints are consuming features; a source node
                # cannot consume lineage (zero-feature manifests must not
                # audit vacuously CLEAN).
                violations.append(
                    {
                        "violation_class": "MISSING_LINEAGE",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": [fid, rid],
                        "detail": "lineage references a source node, not a feature",
                    }
                )
                reasons.append(f"MISSING_LINEAGE:{rid}")
                continue
            # Source binding (FIX-R2 P1-R2-01): the witness targets the
            # bound node; an unbound row witnesses only [feature, record].
            bound, problem, problem_detail = binding
            if bound is not None:
                witness = _bfs_witness(parents, fid, bound) + [rid]
            else:
                witness = [fid, rid]
                violations.append(
                    {
                        "violation_class": problem,
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": [fid, rid],
                        "detail": problem_detail,
                    }
                )
                reasons.append(f"{problem}:{rid}")
            # Asset isolation is deterministic and runs before the
            # availability checks (FIX-R2 P2-R2-01): UNKNOWN availability
            # must not hide an established CROSS_ENTITY. A LEAK-class asset
            # finding is terminal for the row's temporal checks.
            asset_terminal = False
            scope = node.get("scope", "same_asset")
            if row.get("consumer_asset_id") != dec["asset_id"]:
                violations.append(
                    {
                        "violation_class": "CROSS_ENTITY",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": witness,
                        "detail": "lineage consumer asset differs from the decision asset",
                    }
                )
                asset_terminal = True
            elif scope == "same_asset" and fact.get("asset_id") != dec["asset_id"]:
                violations.append(
                    {
                        "violation_class": "CROSS_ENTITY",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": witness,
                        "detail": "same_asset feature consumed a record from another asset",
                    }
                )
                asset_terminal = True
            elif scope == "cross_asset":
                feature_universe = node.get("universe_id")
                decision_universe = dec.get("universe_id")
                if (
                    feature_universe is not None
                    and decision_universe is not None
                    and feature_universe != decision_universe
                ):
                    violations.append(
                        {
                            "violation_class": "UNIVERSE_MISMATCH",
                            "record_id": rid,
                            "feature_id": fid,
                            "witness_path": witness,
                            "detail": (
                                "cross_asset feature universe differs from the decision universe"
                            ),
                        }
                    )
                    reasons.append(f"UNIVERSE_MISMATCH:{rid}")
                # Universe uncertainty is additive: temporal checks still run.
                if feature_universe not in universe_members:
                    violations.append(
                        {
                            "violation_class": "UNIVERSE_MEMBERSHIP_UNVERIFIED",
                            "record_id": rid,
                            "feature_id": fid,
                            "witness_path": witness,
                            "detail": (
                                "no member list declared for the feature universe, "
                                "membership unverified"
                            ),
                        }
                    )
                    reasons.append(f"UNIVERSE_MEMBERSHIP_UNVERIFIED:{rid}")
                elif fact["asset_id"] not in universe_members[feature_universe]:
                    violations.append(
                        {
                            "violation_class": "CROSS_ENTITY",
                            "record_id": rid,
                            "feature_id": fid,
                            "witness_path": witness,
                            "detail": (
                                "source asset is not a declared member of the feature universe"
                            ),
                        }
                    )
                    asset_terminal = True
            # Availability disclosure comes after the deterministic asset
            # findings; temporal checks below need a determinable eff.
            # UNKNOWN_AVAILABILITY carries the row's witness (through the
            # bound source node when bound), like every other finding.
            if fact.get("availability_basis") == "UNKNOWN":
                reasons.append(f"UNKNOWN_AVAILABILITY:{rid}")
                violations.append(
                    {
                        "violation_class": "UNKNOWN_AVAILABILITY",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": witness,
                        "detail": "availability basis is UNKNOWN",
                    }
                )
                continue
            eff = effective(fact)
            if eff is None:
                reasons.append(f"UNKNOWN_AVAILABILITY:{rid}")
                violations.append(
                    {
                        "violation_class": "UNKNOWN_AVAILABILITY",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": witness,
                        "detail": "OBSERVED mode requires ingested_at",
                    }
                )
                continue
            if asset_terminal:
                continue
            kind = fact.get("event_time_kind", "OBSERVATION")
            event_time = _parse(fact.get("event_time")) if kind != "PREANNOUNCED_SCHEDULE" else None
            if event_time is not None and event_time > decision_time:
                if kind == "UNKNOWN":
                    # Additive: revision/availability checks still run.
                    reasons.append(f"EVENT_TIME_KIND_UNKNOWN:{rid}")
                    violations.append(
                        {
                            "violation_class": "EVENT_TIME_KIND_UNKNOWN",
                            "record_id": rid,
                            "feature_id": fid,
                            "witness_path": witness,
                            "detail": (
                                "event_time is after the decision time "
                                "and its kind is undeclared"
                            ),
                        }
                    )
                else:
                    violations.append(
                        {
                            "violation_class": "FUTURE_EVENT",
                            "record_id": rid,
                            "feature_id": fid,
                            "witness_path": witness,
                            "detail": "event_time is after the decision time",
                        }
                    )
                    continue
            supersedes = fact.get("supersedes_id")
            if supersedes and supersedes in facts:
                old = facts[supersedes]
                old_eff = effective(old)
                if old_eff is not None and not is_late(old_eff) and is_late(eff):
                    violations.append(
                        {
                            "violation_class": "LATE_REVISION",
                            "record_id": rid,
                            "feature_id": fid,
                            "witness_path": witness,
                            "detail": "revision visible only after the decision time",
                        }
                    )
                    continue
            if is_late(eff):
                violations.append(
                    {
                        "violation_class": "AVAILABILITY_AFTER_CUTOFF",
                        "record_id": rid,
                        "feature_id": fid,
                        "witness_path": witness,
                        "detail": "effective availability is not before the decision time",
                    }
                )
                continue

        for acc in access_by_decision.get(did, []):
            # Validate the request timestamp and chronology too: an
            # unparseable requested_at or a response preceding its
            # request is invalid evidence, rejected like the core.
            requested_at = _parse(acc.get("requested_at"))
            returned_at = _parse(acc.get("returned_at"))
            if (
                requested_at is not None
                and returned_at is not None
                and requested_at > returned_at
            ):
                raise ValueError(
                    "requested_at must be <= returned_at "
                    "(impossible agent chronology)"
                )
            _ws = _parse(acc.get("requested_window_start"))
            _we = _parse(acc.get("requested_window_end"))
            if _ws is not None and _we is not None and _ws > _we:
                raise ValueError(
                    "requested_window_start must be <= requested_window_end"
                )
            window_start = _parse(acc.get("requested_window_start"))
            window_end = _parse(acc.get("requested_window_end"))
            mismatch = False
            offender = None
            if returned_at is not None and returned_at > decision_time:
                mismatch = True
            if window_end is not None and window_end > decision_time:
                mismatch = True
            # Every supplied window endpoint is judged: a future start,
            # or a start with no end (unbounded window), crosses the
            # decision time.
            if window_start is not None and (
                window_start > decision_time or window_end is None
            ):
                mismatch = True
            for rid in acc.get("record_ids", []):
                fact = facts.get(rid)
                if fact is None:
                    continue
                # FIX-T013 F-01: mirror the core — UNKNOWN basis (or no
                # determinable effective time) is an INDETERMINATE reason,
                # never CLEAN; the effective time is judged at returned_at.
                if fact.get("availability_basis") == "UNKNOWN":
                    reasons.append(f"UNKNOWN_AVAILABILITY:{rid}")
                    continue
                eff = effective(fact)
                if eff is None:
                    reasons.append(f"UNKNOWN_AVAILABILITY:{rid}")
                    continue
                if (returned_at is not None and eff > returned_at) or is_late(eff):
                    mismatch = True
                    if offender is None:
                        offender = rid
                # Returned records get lineage event-time semantics (§9.2).
                kind = fact.get("event_time_kind", "OBSERVATION")
                event_time = _parse(fact.get("event_time"))
                if (
                    event_time is not None
                    and event_time > decision_time
                    and kind != "PREANNOUNCED_SCHEDULE"
                ):
                    if kind == "UNKNOWN":
                        reasons.append(f"EVENT_TIME_KIND_UNKNOWN:{rid}")
                    else:
                        mismatch = True
                        if offender is None:
                            offender = rid
            if mismatch:
                violations.append(
                    {
                        "violation_class": "AGENT_WINDOW_MISMATCH",
                        # Window-only crossings name no record.
                        "record_id": offender,
                        "feature_id": None,
                        "witness_path": [],
                        "detail": "agent access crosses the decision time",
                    }
                )
            if not acc.get("record_ids"):
                reasons.append(f"LINEAGE_INCOMPLETE:{acc.get('agent_id')}")

        leak_classes = {
            v["violation_class"]
            for v in violations
            if v["violation_class"] not in INDETERMINATE_CLASSES
        }
        indeterminate = any(
            v["violation_class"] in INDETERMINATE_CLASSES for v in violations
        ) or bool(reasons)
        if leak_classes:
            status = "LEAK"
        elif indeterminate:
            status = "INDETERMINATE"
        elif not rows:
            status = "REPLAY_ONLY"
        else:
            status = "CLEAN"
        results.append(
            {
                "decision_id": did,
                "status": status,
                "violations": violations,
                "reasons": reasons,
            }
        )

    summary = {
        "LEAK": sum(1 for r in results if r["status"] == "LEAK"),
        "CLEAN": sum(1 for r in results if r["status"] == "CLEAN"),
        "INDETERMINATE": sum(1 for r in results if r["status"] == "INDETERMINATE"),
        "REPLAY_ONLY": sum(1 for r in results if r["status"] == "REPLAY_ONLY"),
    }
    return {"decisions": results, "summary": summary}
