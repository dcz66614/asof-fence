"""Independent-oracle parity (T011): the DuckDB-backed core must agree with
the pure-stdlib oracle on every fixed case — status, violation classes, and
witness paths. Any divergence is a defect in one of the two implementations.
"""

import json

from asoffence.core.models import Bundle
from asoffence.core.replay import audit_bundle as core_audit
from tests.oracle.cases import build_all_cases
from tests.oracle.oracle import audit_bundle as oracle_audit


def _core_violations(bundle: Bundle) -> list[dict]:
    out: list[dict] = []
    for dec in core_audit(bundle).decisions:
        for f in dec.findings:
            out.append(
                {
                    "violation_class": f.violation_class,
                    "record_id": f.record_id,
                    "feature_id": f.feature_id,
                    "witness_path": f.witness_path,
                }
            )
    return out


def _oracle_violations(bundle_dict: dict) -> list[dict]:
    out: list[dict] = []
    for dec in oracle_audit(bundle_dict)["decisions"]:
        for v in dec["violations"]:
            out.append(
                {
                    "violation_class": v["violation_class"],
                    "record_id": v["record_id"],
                    "feature_id": v["feature_id"],
                    "witness_path": v["witness_path"],
                }
            )
    return out


def test_parity_60_fixed_cases():
    cases = build_all_cases()
    assert len(cases) == 60
    for case in cases:
        bundle_dict = json.loads(json.dumps(case["bundle"]))
        core = core_audit(Bundle(**bundle_dict))
        oracle = oracle_audit(bundle_dict)
        assert len(core.decisions) == len(oracle["decisions"]) == 1
        assert core.decisions[0].status == oracle["decisions"][0]["status"], case["case_id"]
        core_v = sorted(
            _core_violations(Bundle(**bundle_dict)),
            key=lambda v: (v["violation_class"], str(v["record_id"]), str(v["feature_id"])),
        )
        oracle_v = sorted(
            _oracle_violations(bundle_dict),
            key=lambda v: (v["violation_class"], str(v["record_id"]), str(v["feature_id"])),
        )
        assert core_v == oracle_v, case["case_id"]


def test_parity_presets():
    from asoffence.data.presets import PRESET_SPECS, build_preset

    for preset_id in sorted(PRESET_SPECS):
        bundle = build_preset(preset_id)
        bundle_dict = json.loads(bundle.model_dump_json())
        core = core_audit(bundle)
        oracle = oracle_audit(bundle_dict)
        assert core.decisions[0].status == oracle["decisions"][0]["status"], preset_id
        assert _core_violations(bundle) == _oracle_violations(bundle_dict), preset_id
