# Coding Standards — media-studio

Canonical repository coding standards evaluated during the `code-review` **Standards** axis and human code review.

- **Mode**: `standalone`
- **Active Stacks**: `python`

## Scope and Non-Duplication Rule

- Reserve this document for **judgement calls**, cross-file consistency, architectural conventions, and explicit overrides that automated tools cannot verify.
- Do **not** duplicate mechanical formatting, import-order, or syntax rules already enforced by `scripts/verify_pipeline.py` and stack linters. If a recurring mistake can be caught deterministically, add a linter rule or CI check instead of prose here.

## Repository Judgement Calls

### 1. Module Size Ceiling and Architecture Headers
- Keep every Python module in `src/media_studio/` under 600 lines; split by responsibility before adding to a module that approaches the ceiling (measured by `scripts/check_module_loc.py`).
- Every non-trivial source file begins with an architecture header (`Purpose`, `Data & Logic Flow`, `Key Components`), per `AGENTS.md` section 2.
- Maintain 2 blank lines between major functions, classes, and distinct logic sections.

### 2. Test-Driven and Offline-First Verification
- Write the failing test first (`RED`) and verify the failure reason before implementation (`GREEN`).
- Unit tests run 100% offline: `pytest -m "not slow and not network"`. Heavy render engines (EffectCraft, FilmCraft, Blender) are host binaries; tests that need them skip via `skipif` guards or stub through `tests/conftest.py`, and full-render integration tests never assume the engines exist.

### 3. Facade Stability Across Module Splits
- When splitting a monolith module, preserve the original import surface with a re-export facade (see `media_studio/promo.py`, `media_studio/effectcraft.py`, `media_studio/svg_kit.py`, `media_studio/mlt.py`, and the `legacy/` package).
- Keep monkeypatchability: tests patch `media_studio.<module>.<name>`; facades use module-level proxy lookups so patch targets keep working.
- Retired implementation lives under `src/media_studio/legacy/` and is never imported by new code.

### 4. Optional Dependencies Degrade Explicitly
- Optional extras (`rhythm`, `vector`, `tts`, `sam2`) raise an actionable error naming the extra when missing (for example `pip install -e ".[rhythm]"`); never fall back silently to a weaker engine.
- Engine binaries resolve through one documented order (explicit arg, env override, PATH, pinned path from `media-engines.json`) and raise one error naming the install steps.

### 5. Verification Gates Ownership
- `scripts/verify_pipeline.py` is the single gate entrypoint; add new checks there (not in CI YAML only) so pre-commit and CI stay identical.
- `whitelist.py` carries vulture false positives, one rationale group per entry; never silence findings by editing the pipeline.
- Update `docs/contracts/doc-contracts.json` when a code path's governing documentation changes, in the same commit as the code.

### 6. Cross-Stack Standards

#### Naming and Intent
- Name functions, types, modules, and error codes after the media domain concept they represent (`promo_backdrop`, `avsync`, `svg_trace`); avoid vague catch-alls (`util`, `helper`, `misc`, `common`).

#### Error Handling and Observability
- Raise specific exception types with actionable context; every craft/engine error message names the tool, the failed operation, and the next step.
- Keep secrets, tokens, and absolute user paths out of tool results and log lines.

#### Change Discipline and Scope
- Keep changes surgical and scoped to the task; avoid speculative abstractions (KISS/YAGNI).
- Do not mix unrelated formatting sweeps or refactors into feature or bugfix commits.
- After adding or modifying symbols, run `codegraph sync .` (local developer tooling; never referenced in commits or PRs).

### 7. Single Source of Truth for Critical Calculations
- Beat timing, loudness targets, quota math, and cache-key construction each live in one tested canonical function; the function that runs must be the one that is tested.
- A duplicate inline copy of such math anywhere else is a blocking Standards-axis finding.

## Stack-Specific Standards

### Python

- Annotate public functions, methods, and boundary data structures with explicit types.
- Use `pathlib.Path` for filesystem paths instead of string concatenation or hardcoded `/` separators.
- Raise and catch specific exception types with actionable context; never use bare `except:` or swallow errors silently.
- Avoid mutable default arguments and hidden module-level state; inject external dependencies for deterministic testing.
- Prefer frozen dataclasses for tool result payloads; keep them JSON-serializable.

## Fowler Smell Baseline Overrides

`code-review` applies a Fowler code-smell baseline heuristic by default. Document deliberate repository patterns here when a smell warning should be suppressed:

| Smell | Permitted Context / Rationale |
| :--- | :--- |
| Middle Man | Re-export facades (`promo.py`, `effectcraft.py`, `svg_kit.py`, `mlt.py`, `media.py`, `server.py` in media-mcp) deliberately forward to split modules to preserve import paths and monkeypatch targets. |
| Speculative Generality | Optional heavy-stack venvs and engine probes (rhythm, transcribe, Blender, Craft CLIs) skip gracefully at runtime; the skip paths are contract, not dead code. |
