#!/usr/bin/env python3
"""Generate THIRD_PARTY_NOTICES.md from installed distribution metadata (T012).

Reads every distribution in the active venv (importlib.metadata) and records
name, version and license. Run inside the project venv (``uv run``) so the
list matches ``uv.lock``. Output is sorted by name for stable diffs.
"""

from __future__ import annotations

from importlib.metadata import distributions
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    rows: list[tuple[str, str, str]] = []
    for dist in distributions():
        name = dist.metadata["Name"] or "UNKNOWN"
        version = dist.version
        license_text = (dist.metadata.get("License-Expression") or "").strip()
        if not license_text:
            license_text = (dist.metadata.get("License") or "").strip()
        if not license_text or license_text.upper() == "UNKNOWN":
            classifiers = dist.metadata.get_all("Classifier") or []
            licenses = sorted(
                {c.split("::")[-1].strip() for c in classifiers if "License" in c}
            )
            license_text = ", ".join(licenses) if licenses else "UNKNOWN (see package)"
        rows.append((name.lower(), name, version, license_text))
    rows.sort()
    lines = [
        "# Third-Party Notices",
        "",
        "AsOfFence is MIT-licensed (see `LICENSE`). The packages below are its",
        "runtime and development dependencies, as installed from `uv.lock`.",
        "Each remains under its own license; consult the package for full terms.",
        "",
        "| Package | Version | License |",
        "|---|---|---|",
    ]
    for _, name, version, license_text in rows:
        lines.append(f"| {name} | {version} | {license_text} |")
    lines.append("")
    (REPO_ROOT / "THIRD_PARTY_NOTICES.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote THIRD_PARTY_NOTICES.md ({len(rows)} packages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
