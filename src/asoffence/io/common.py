"""Shared input guards for local file importers (T008).

Local paths only, size/row caps, no code execution. See PROJECT_BOOK §14.
"""

from __future__ import annotations

from pathlib import Path

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_ROWS = 1_000_000
MAX_FIELD_CHARS = 100_000


def checked_path(path: str | Path) -> Path:
    text = str(path)
    if "://" in text:
        raise ValueError(f"remote paths are not supported: {text!r}")
    resolved = Path(text).expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f"input file does not exist: {text!r}")
    if resolved.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"input file exceeds {MAX_FILE_BYTES} bytes: {text!r}")
    return resolved


def no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    """json object_pairs_hook that rejects duplicate keys.

    Plain ``json.loads`` keeps the last occurrence of a repeated key,
    silently replacing earlier evidence (FIX-R2 review round 3, P1-02).
    Ambiguous input is rejected, never reinterpreted.
    """
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def parse_value(raw: str | None) -> str | float | int | bool | None:
    if raw is None or raw == "":
        return None
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def clean_row(row: dict) -> dict:
    """Normalize a raw CSV row without rewriting identity.

    Values are preserved verbatim: stripping would silently retarget an
    identifier such as ``" EA"`` onto a different record ``"EA"`` and
    could turn a LEAK into CLEAN (FIX-R2 review round 2, P1-01). A
    whitespace-only cell still counts as empty (dropped, so optional
    fields become None). Header names are stripped — they are schema
    field names, not identity. Padded non-identity values (enums,
    timestamps) are left for model validation to reject: padding is
    never silently reinterpreted.
    """
    cleaned: dict = {}
    for key, value in row.items():
        if key is None:
            raise ValueError("input row has a value without a header")
        key = key.strip()
        if isinstance(value, str):
            if len(value) > MAX_FIELD_CHARS:
                raise ValueError(f"field {key!r} exceeds {MAX_FIELD_CHARS} chars")
            if value.strip() == "":
                continue
        cleaned[key] = value
    return cleaned


__all__ = [
    "MAX_FILE_BYTES",
    "MAX_ROWS",
    "MAX_FIELD_CHARS",
    "checked_path",
    "parse_value",
    "clean_row",
    "no_duplicate_keys",
]
