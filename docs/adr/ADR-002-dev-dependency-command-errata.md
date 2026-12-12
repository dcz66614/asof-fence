# ADR-002: Development-dependency install command errata for the frozen plan

Status: accepted (FIX-R1; formalised in FIX-R2 after GPT final-review R2
finding P2-R2-04).

## Context

IMPLEMENTATION_PLAN §12 （统一验收命令） prescribes:

```bash
uv sync --frozen
uv run ruff check .
uv run mypy src
uv run pytest -q
```

The development tools (ruff, mypy, pytest) are declared in the `dev`
extra of `pyproject.toml`, not in the runtime dependencies. Plain
`uv sync --frozen` therefore installs a runtime-only environment in
which the subsequent gate commands cannot run. This was verified
empirically during T015/FIX-T013 (see `FINAL_QA.md`).

## Decision

The unified acceptance sequence starts with:

```bash
uv sync --frozen --all-extras
```

`--all-extras` installs the `dev` extra alongside the runtime
dependencies, still fully pinned by `uv.lock` (`--frozen` keeps the
lockfile authoritative; no resolution changes).

## Consequences

- `README.md`, `docs/OPERATIONS.md`, and `ENVIRONMENT.md` state
  `uv sync --frozen --all-extras` as the current gate command.
  Historical build-log lines in `ENVIRONMENT.md` that record a plain
  `uv sync --frozen` run are kept as history and marked as such by the
  surrounding text.
- The frozen plan text (§12) is superseded on this point by this ADR;
  the spec files themselves are unchanged. No dependency versions change:
  the same `uv.lock` governs both commands.
