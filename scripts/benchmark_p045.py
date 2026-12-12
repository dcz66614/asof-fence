#!/usr/bin/env python3
"""Performance benchmark (T012).

Workload (plan §13): 100,000 facts, 2,000 decisions, 100 feature nodes,
500,000 lineage edges. Measures wall time and peak memory of a full
``audit_bundle`` run on this VM and writes artifacts/benchmark/benchmark.json
+ benchmark.log. The 10 s target is an acceptance target, not a pre-claimed
score: if the run exceeds it, the bottleneck analysis below is the finding
(the plan forbids cutting correctness for the score).
"""

from __future__ import annotations

import json
import platform
import resource
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from asoffence.core.models import (  # noqa: E402
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
)
from asoffence.core.replay import audit_bundle  # noqa: E402

N_FACTS = 100_000
N_DECISIONS = 2_000
N_NODES = 100
N_EDGES = 500_000


def build_workload() -> Bundle:
    rng_start = datetime(2024, 1, 1, tzinfo=UTC)
    facts: list[FactRecord] = []
    for i in range(N_FACTS):
        facts.append(
            FactRecord(
                record_id=f"F-{i:06d}",
                asset_id=f"T{i % 50:02d}",
                field="eps" if i % 2 == 0 else "close",
                value=float(i % 1000),
                event_time=rng_start + timedelta(days=i % 700),
                available_at=rng_start + timedelta(days=i % 700, hours=6),
                ingested_at=rng_start + timedelta(days=i % 700, hours=6, minutes=5),
                availability_basis="EXACT",
                source_id="synthetic-bench",
                revision_id="1",
            )
        )
    nodes: list[FeatureNode] = [
        FeatureNode(feature_id="fundamentals.eps", kind="source"),
        FeatureNode(feature_id="market.close", kind="source"),
    ]
    # 98 derived features in a chain + fan-out over the two sources.
    for j in range(N_NODES - 2):
        parents = (
            ["fundamentals.eps"] if j % 2 == 0 else ["market.close"]
            if j == 1
            else [f"feat_{j - 1:03d}"]
        )
        nodes.append(
            FeatureNode(
                feature_id=f"feat_{j:03d}",
                kind="feature",
                op="latest",
                parents=parents,
            )
        )
    decisions: list[Decision] = []
    for k in range(N_DECISIONS):
        decisions.append(
            Decision(
                decision_id=f"D-{k:04d}",
                asset_id=f"T{k % 50:02d}",
                decision_time=rng_start + timedelta(days=350 + (k % 350)),
            )
        )
    lineage: list[LineageRow] = []
    for e in range(N_EDGES):
        lineage.append(
            LineageRow(
                decision_id=f"D-{e % N_DECISIONS:04d}",
                feature_id=f"feat_{e % (N_NODES - 2):03d}",
                source_record_id=f"F-{e % N_FACTS:06d}",
                consumer_asset_id=f"T{e % 50:02d}",
                dependency_role="input",
            )
        )
    return Bundle(
        facts=facts,
        decisions=decisions,
        manifest=FeatureManifest(nodes=nodes),
        lineage=lineage,
    )


def main() -> int:
    t0 = time.monotonic()
    bundle = build_workload()
    t_build = time.monotonic() - t0
    t1 = time.monotonic()
    result = audit_bundle(bundle)
    t_audit = time.monotonic() - t1
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    summary = result.summary
    payload = {
        "workload": {
            "facts": N_FACTS,
            "decisions": N_DECISIONS,
            "feature_nodes": N_NODES,
            "lineage_edges": N_EDGES,
        },
        "timings_s": {
            "build_workload": round(t_build, 3),
            "audit_bundle": round(t_audit, 3),
            "total": round(t_build + t_audit, 3),
        },
        "target_s": 10.0,
        # Target applies to the audit engine run; workload construction is
        # test-harness overhead and is reported separately.
        "target_met": t_audit <= 10.0,
        "peak_rss_mb": round(peak_mb, 1),
        "summary": summary,
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpus": __import__("os").cpu_count(),
        },
    }
    out_dir = REPO_ROOT / "artifacts" / "benchmark"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    log_lines = [
        f"workload: {N_FACTS} facts, {N_DECISIONS} decisions, "
        f"{N_NODES} nodes, {N_EDGES} edges",
        f"build: {t_build:.3f}s",
        f"audit: {t_audit:.3f}s (target <= 10s: {payload['target_met']})",
        f"total incl. workload build: {t_build + t_audit:.3f}s",
        f"peak RSS: {peak_mb:.1f} MB",
        f"summary: {summary}",
        f"platform: {payload['environment']['platform']}",
    ]
    (out_dir / "benchmark.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print("\n".join(log_lines))
    # The 10 s audit target is a release gate: fail loudly (nonzero exit)
    # so exit-code automation cannot silently accept a regression.
    return 0 if payload["target_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
