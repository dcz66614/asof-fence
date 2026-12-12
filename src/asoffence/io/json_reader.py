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
