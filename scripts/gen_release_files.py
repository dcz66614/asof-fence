"""Generate release files (T014): REVIEW_PACK_01.md, REVIEW_INDEX.md, SHA256SUMS.

REVIEW_PACK_01.md embeds every ``src/asoffence/**/*.py`` file verbatim with
its SHA-256, so a reviewer can verify the frozen source without unzipping
anything. SHA256SUMS covers every file in the release tree except itself.
Run from the repo root; re-run at freeze time and verify the hashes match.
"""

from __future__ import annotations

import hashlib
import subprocess
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".hypothesis",
}
EXCLUDE_FILES = {"SHA256SUMS"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def release_files() -> list[Path]:
    out: list[Path] = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in EXCLUDE_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.name in EXCLUDE_FILES:
            continue
        out.append(path)
    return out


def fence_for(text: str) -> str:
    longest = 0
    run = 0
    for ch in text:
        if ch == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return "`" * (max(longest + 1, 3))


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


# Paths whose last-touching commit defines the code commit (FIX-R2-06:
# release files must label WHICH commit they cite — code, review-pack
# generation, and freeze commits are different objects).
CODE_PATHS = ["src", "tests", "scripts", "docs", "examples", "pyproject.toml", "uv.lock"]


def code_commit() -> str:
    """Last commit touching product paths; the tree the gates ran on."""
    try:
        return subprocess.run(
            ["git", "log", "-1", "--format=%H", "--", *CODE_PATHS],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def require_clean_src() -> None:
    """Fail closed: the pack must embed a committed tree, byte-identical
    to the code commit. Refuse to generate from a dirty src/ tree."""
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", "src"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    if status:
        raise SystemExit(
            "refusing to generate release files: src/ working tree is dirty "
            f"(commit first so the pack embeds a committed tree):\n{status}"
        )
    diff = subprocess.run(
        ["git", "diff", "--quiet", code_commit(), "--", "src"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if diff.returncode != 0:
        raise SystemExit(
            "refusing to generate release files: src/ differs from the code "
            "commit; the pack would not be byte-identical to it"
        )


def gen_review_pack() -> Path:
    src_files = sorted((ROOT / "src").rglob("*.py"))
    lines = [
        "# P045 AsOfFence — Review Pack 01 (frozen source)",
        "",
        f"- Generated: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"- Code commit: `{code_commit()}` (last commit touching "
        "src/tests/scripts/docs/examples; the embedded files are "
        "byte-identical to this commit's tree)",
        f"- Review-pack generation commit (HEAD at generation): `{git_commit()}`",
        "- Freeze commit: the commit containing this pack — recorded in "
        "`FREEZE.md` (coordinator dir) and the review brief; a file cannot "
        "contain its own commit hash. See `RELEASE_MANIFEST.json` `commits`.",
        f"- Files embedded: {len(src_files)} (every `src/asoffence/**/*.py`)",
        "- Each section gives the file's SHA-256, then the file verbatim.",
        "",
    ]
    for path in src_files:
        rel = path.relative_to(ROOT)
        text = path.read_text(encoding="utf-8")
        fence = fence_for(text)
        lines += [
            f"## `{rel}`",
            "",
            f"SHA-256: `{sha256(path)}`",
            "",
            f"{fence}python",
            text.rstrip("\n"),
            fence,
            "",
        ]
    out = ROOT / "REVIEW_PACK_01.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def gen_review_index(pack: Path) -> Path:
    src_files = sorted((ROOT / "src").rglob("*.py"))
    lines = [
        "# P045 AsOfFence — Review Index",
        "",
        f"- Generated: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"- Code commit: `{code_commit()}` (last commit touching "
        "src/tests/scripts/docs/examples; the review pack embeds this "
        "commit's tree byte-identically)",
        f"- Review-pack generation commit (HEAD at generation): `{git_commit()}`",
        "- Freeze commit: the commit containing this index — recorded in "
        "`FREEZE.md` (coordinator dir) and the review brief. See "
        "`RELEASE_MANIFEST.json` `commits`.",
        "",
        "## Review packs",
        "",
        "| Pack | Contents |",
        "|---|---|",
        f"| `REVIEW_PACK_01.md` ({sha256(pack)[:12]}…) | All {len(src_files)} "
        "source files under `src/asoffence/`, verbatim, each with SHA-256 |",
        "",
        "## Review records",
        "",
        "| Document | Contents |",
        "|---|---|",
        "| `CODE_REVIEW.md` | Builder T013 review (same session) — findings (1 P1 "
        "fixed, 0 P0, 7 P3 notes), adversarial probe evidence, re-verification |",
        "| `INDEPENDENT_REVIEW_T013.md` | Independent T013 review (fresh session) — "
        "GO-WITH-FIXES: 1 P1, 2 P2s, 3 P3s; all six fixed in FIX-T013 |",
        "| `REVIEW_PACK_01.md` | Frozen source, verbatim, per-file SHA-256 |",
        "| `RELEASE_MANIFEST.json` | Freeze identity: labeled commits (code / "
        "review-pack / freeze), gate numbers |",
        "| `FREEZE.md` (coordinator dir) | Freeze record (all three commit "
        "hashes + zip SHA-256) and clean-copy verification |",
        "| `GPT_FINAL_REVIEW_R1.md` (coordinator dir) | GPT R1 verdict: FAIL "
        "(0 P0 / 3 P1 / 6 P2), verified against the live conversation |",
        "| `GPT_FINAL_REVIEW_R2.md` (coordinator dir) | GPT R2 verdict: FAIL "
        "(0 P0 / 1 P1 / 5 P2) — P1-R2-01 source-node binding, P2-R2-01..05 |",
        "| `FIX_R1_REVIEW.md` | Independent Astra review of FIX-R1 (round 3 PASS) |",
        "| `FIX_R2_REVIEW.md` | Independent Astra review of FIX-R2 |",
        "| `docs/adr/ADR-001-event-time-kind-record-level.md` | Record-level "
        "`event_time_kind` contract (P2-R2-03) |",
        "| `docs/adr/ADR-002-dev-dependency-command-errata.md` | "
        "`uv sync --frozen --all-extras` errata for the frozen plan (P2-R2-04) |",
        "| `FINAL_QA.md` | Gate records: T015, FIX-T013, FIX-R1, FIX-R2 "
        "(276 tests, raw logs in `artifacts/qa/`) |",
        "| `DAY1_GATE.md` | Day-1 gate record |",
        "| `docs/COMPETITION.md` | Neighbour analysis (AhaSignals PIT Input "
        "Checker as top neighbour) |",
        "",
        "## Source files in the pack",
        "",
    ]
    for path in src_files:
        rel = path.relative_to(ROOT)
        lines.append(f"- `{rel}` — SHA-256 `{sha256(path)}`")
    lines.append("")
    out = ROOT / "REVIEW_INDEX.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def gen_sha256sums() -> Path:
    lines = []
    for path in release_files():
        rel = path.relative_to(ROOT)
        lines.append(f"{sha256(path)}  {rel.as_posix()}")
    out = ROOT / "SHA256SUMS"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def main() -> int:
    require_clean_src()
    pack = gen_review_pack()
    index = gen_review_index(pack)
    sums = gen_sha256sums()
    print(f"wrote {pack} ({pack.stat().st_size} B)")
    print(f"wrote {index} ({index.stat().st_size} B)")
    print(f"wrote {sums} ({len(sums.read_text().splitlines())} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
