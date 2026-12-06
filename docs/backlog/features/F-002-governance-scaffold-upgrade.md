# Feature Log: F-002 Governance Scaffold Upgrade

- **Parent Plan**: [`.planning/README.md`](../../.planning/README.md) (workspace `project-scaffold` governance standard; no dedicated epic plan)
- **Target Issue**: n/a (governance standardization)
- **Status**: In Progress (lands with the governance scaffold commit)
- **Author**: AI Agent / Developer

## 1. Problem Statement & Scope
Apply the latest workspace `project-scaffold` governance model to media-studio:
canonical agent contract upgrade, canonical coding standards, the portable
two-axis `code-review` skill, the documentation drift gate with a contract
map, the vulture dead-code gate, CI wiring, and the architecture headers the
audit samples.

## 2. Implementation Checklist
- [x] Upgraded `AGENTS.md` to the latest scaffold contract (documentation
      drift, dead-code, and E2E gate sections; mandatory pre-commit
      `code-review` clause; no-PR-to-main-for-unfinished-work rule).
- [x] Authored `CODING_STANDARDS.md` (judgement calls: module ceiling,
      architecture headers, offline-first TDD, facade stability, explicit
      optional-dependency degradation, single canonical calculation rule).
- [x] Added `.agents/skills/code-review/SKILL.md` and cataloged it in
      `.agents/skills/README.md`; referenced the review gate from
      `.agents/skills/feature-dev-workflow/SKILL.md`.
- [x] Added `scripts/doc_drift_check.py` + `docs/contracts/doc-contracts.json`
      (`src/media_studio/**` to `docs/ARCHITECTURE.md` + `README.md`,
      `schemas/**` to `docs/ARCHITECTURE.md`, `scripts/**` + `.githooks/**`
      to `AGENTS.md`; stale references to the retired Remotion renderer fail).
- [x] Wired the vulture dead-code gate into `scripts/verify_pipeline.py`
      (`whitelist.py` carries documented false positives) and added `vulture`
      to the CI install so full mode blocks.
- [x] Documented the governance gates in `docs/ARCHITECTURE.md` section 5.
- [x] Added architecture headers to the ten test files the audit samples.
- [x] Removed dead code the gate flagged; whitelisted the false positives
      with per-group rationale. The two-axis review round caught an
      over-broad removal that had taken out live EDL and aistudio provider
      tests; that coverage was restored and only the provably dead helpers
      (`_write_edl`, `FakeAistudioClient`) were removed.
- [x] `project-scaffold audit .` passes 25/25 with zero warnings.

## 3. Objective Verification Matrix
| Command | Result | Notes |
| :--- | :--- | :--- |
| `python3 scripts/verify_pipeline.py --fast` | PASS | ruff, pytest smoke, vulture (warn), drift gate |
| `python3 scripts/verify_pipeline.py` | PASS | full pytest, vulture blocking, drift gate |
| `python3 scripts/sync_backlog_status.py --check` | PASS | Planning and backlog parity |
| `project-scaffold audit .` | 30/30 PASS | Zero warnings after adding `.github/CODEOWNERS` (Tier R) |
