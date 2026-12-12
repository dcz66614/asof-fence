"""Security / privacy / offline tests (T012).

- No network use: the audit runs with the socket module disabled.
- No remote imports: ``src/`` contains no requests/httpx/socket/urllib network
  client usage (checked by scanning the tree).
- Input limits: oversized (sparse) files and formula-like values are rejected
  or stored as inert text, never executed.
- Localhost binding: the smoke script launches Streamlit with
  ``--server.address 127.0.0.1``; the app itself never binds 0.0.0.0.
"""

import socket
from pathlib import Path

import pytest

from asoffence.core.replay import audit_bundle
from asoffence.data.presets import build_preset
from asoffence.io.common import MAX_FILE_BYTES
from asoffence.io.loaders import load_bundle

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_audit_runs_with_network_disabled(monkeypatch):
    """The audit path must not touch the network at all."""

    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted during audit")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    bundle = build_preset("AF-A")
    result = audit_bundle(bundle)
    assert result.decisions[0].status == "LEAK"


def test_no_network_client_imports_in_src():
    banned = ("import requests", "import httpx", "import socket", "urllib.request")
    hits: list[str] = []
    for path in (REPO_ROOT / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in banned:
            if token in text:
                hits.append(f"{path.relative_to(REPO_ROOT)}: {token}")
    assert hits == [], hits


def test_oversized_sparse_file_rejected(tmp_path):
    big = tmp_path / "big.csv"
    with big.open("wb") as fh:
        fh.truncate(MAX_FILE_BYTES + 1)
    paths = tmp_path / "decisions.csv"
    paths.write_text("decision_id,asset_id,decision_time\n", encoding="utf-8")
    with pytest.raises(ValueError, match="exceeds"):
        load_bundle(
            big,
            tmp_path / "decisions.csv",
            REPO_ROOT / "examples" / "AF-F" / "features.json",
        )


def test_formula_value_is_inert_text(tmp_path):
    import csv

    bundle = build_preset("AF-F")
    facts_path = tmp_path / "facts.csv"
    with facts_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["record_id", "asset_id", "field", "value", "available_at",
                        "ingested_at", "availability_basis", "source_id", "revision_id"],
        )
        writer.writeheader()
        for fact in bundle.facts:
            writer.writerow(
                {
                    "record_id": fact.record_id,
                    "asset_id": fact.asset_id,
                    "field": fact.field,
                    "value": "=1+1" if fact.field == "eps" else fact.value,
                    "available_at": "2025-02-13T10:00:00Z",
                    "ingested_at": "2025-02-13T10:01:00Z",
                    "availability_basis": "EXACT",
                    "source_id": "synthetic-sec",
                    "revision_id": "1",
                }
            )
    loaded = load_bundle(
        facts_path,
        REPO_ROOT / "examples" / "AF-F" / "decisions.csv",
        REPO_ROOT / "examples" / "AF-F" / "features.json",
        REPO_ROOT / "examples" / "AF-F" / "lineage.csv",
    )
    eps = next(f for f in loaded.facts if f.field == "eps")
    assert eps.value == "=1+1"  # stored as text, never evaluated
    assert audit_bundle(loaded).decisions[0].status == "CLEAN"


def test_smoke_script_binds_localhost_only():
    text = (REPO_ROOT / "scripts" / "smoke_ui.py").read_text(encoding="utf-8")
    assert '"--server.address"' in text and '"127.0.0.1"' in text
    assert "0.0.0.0" not in text
