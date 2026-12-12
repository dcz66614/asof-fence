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
