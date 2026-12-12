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
