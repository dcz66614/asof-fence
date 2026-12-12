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
