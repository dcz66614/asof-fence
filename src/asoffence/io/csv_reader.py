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
