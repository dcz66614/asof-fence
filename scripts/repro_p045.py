#!/usr/bin/env python3
"""Reproducibility entry point for P045 AsOfFence (T003).

Usage:
    python scripts/repro_p045.py --self-test [--dump-fixtures]
    python scripts/repro_p045.py --preset AF-A

--self-test runs the independent oracle over the 60 fixed cases and checks
every expected label (50 planted leaks detected, 10 clean with zero false
positives, witness paths ending at the violating record). Exit 0 iff all pass.
--dump-fixtures writes the 60 cases to tests/fixtures/cases.json for the record.
--preset audits one demo preset with the oracle and prints its verdict.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tests.oracle.cases import build_all_cases  # noqa: E402
from tests.oracle.oracle import audit_bundle  # noqa: E402


def self_test(verbose: bool = True) -> int:
    cases = build_all_cases()
    leaks = cleans = failures = 0
    failed_ids: list[str] = []
    for case in cases:
        result = audit_bundle(case["bundle"])
        dec = result["decisions"][0]
        got_classes = sorted({v["violation_class"] for v in dec["violations"]})
        ok = (
            dec["status"] == case["expected_status"]
            and got_classes == case["expected_classes"]
        )
        if case["expected_status"] == "LEAK":
            leaks += 1
            ok = ok and any(
                v["record_id"] == case["expected_record_id"] for v in dec["violations"]
            )
        else:
            cleans += 1
            ok = ok and dec["violations"] == []
        if not ok:
            failures += 1
            failed_ids.append(case["case_id"])
    if verbose:
        print(f"fixed cases: {len(cases)} (leaks={leaks}, clean={cleans})")
        print(f"failures: {failures} {failed_ids}")
    return 0 if failures == 0 and leaks == 50 and cleans == 10 else 1


def dump_fixtures() -> Path:
    out = REPO_ROOT / "tests" / "fixtures" / "cases.json"
    cases = build_all_cases()
    out.write_text(json.dumps(cases, indent=2, sort_keys=True), encoding="utf-8")
    print(f"wrote {out} ({len(cases)} cases)")
    return out


def preset_check(preset_id: str) -> int:
    from asoffence.data.presets import (
        build_preset,
        preset_expected_classes,
        preset_expected_status,
    )

    bundle = build_preset(preset_id)
    result = audit_bundle(json.loads(bundle.model_dump_json()))
    dec = result["decisions"][0]
    got_classes = sorted({v["violation_class"] for v in dec["violations"]})
    print(f"preset {preset_id}: status={dec['status']} classes={got_classes}")
    for v in dec["violations"]:
        print(f"  {v['violation_class']} record={v['record_id']} path={v['witness_path']}")
    ok = (
        dec["status"] == preset_expected_status(preset_id)
        and got_classes == preset_expected_classes(preset_id)
    )
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P045 AsOfFence repro entry point")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--dump-fixtures", action="store_true")
    parser.add_argument("--preset", default=None)
    args = parser.parse_args(argv)
    code = 0
    if args.dump_fixtures:
        dump_fixtures()
    if args.self_test:
        code = self_test() or code
    if args.preset:
        code = preset_check(args.preset) or code
    if not (args.self_test or args.dump_fixtures or args.preset):
        parser.print_help()
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
