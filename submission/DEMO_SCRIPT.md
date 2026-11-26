# Demo Script — Click Coding Task Factory (5–7 Minutes)

**Presenter Goal**: Walk judges cleanly through the problem, verified pinned Click baseline, deterministic factory architecture, one complete Harbor task package, live `nop` (`0.0`) vs. `oracle` (`1.0`) container validation, and the 5-task summary.

---

## Beat 1 — Introduce the Challenge (~0:30)
- **On Screen**: Open [`submission/README.md`](README.md) or terminal at project root `code-factory`.
- **Talking Points**:
  - *"Our project for Innodata AI Hackathon Track 1 is the Coding Task Factory. Instead of manually crafting benchmark problems, our factory analyzes one real open-source repository—`pallets/click`—and automatically produces five distinct, Harbor `0.25.0`-compatible feature-development tasks with decoupled black-box tests, isolated Docker environments, and empirical baseline-vs-oracle proof."*

## Beat 2 — Selected Repository & Pinned Commit (~0:35)
- **Command**:
  ```bash
  git -C repositories/click remote -v
  git -C repositories/click describe --tags --exact-match
  git -C repositories/click rev-parse HEAD
  git -C repositories/click status --porcelain
  ```
- **On Screen**: Shows `https://github.com/pallets/click`, tag `8.5.1`, exact 40-char SHA `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`, and an empty working tree status.
- **Talking Points**:
  - *"All five tasks pin this exact unmodified Click 8.5.1 commit. In Phase 1, Click's baseline test suite passed cleanly (2,351 passed on Windows host; 2,434 passed in Linux Docker Stage C)."*

## Beat 3 — Show Factory Architecture (~0:50)
- **On Screen**: Show [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) flowchart or list `src/code_factory/`:
  ```bash
  Get-ChildItem src\code_factory -Directory
  ```
- **Talking Points**:
  - *"Notice the clear architectural split: `analyzer/` inspects all 17 Click modules via AST and captures critical invariants like `test_imports.py` (`ALLOWED_IMPORTS`) and `test_info_dict.py`. `ideation/` enforces our Bug-Fix Prohibition Gate and proves upstream novelty, then solves a combinatorial diversity optimization problem across all 5-task subsets—yielding zero file or symbol overlap (`max Jaccard = 0.0`) across 5 distinct subsystems."*
  - *"In `synthesis/`, `test_generator.py` never receives `solution.patch`—feature tests are generated strictly from `instruction.md` and `RepoProfile`."*

## Beat 4 — Demonstrate Task Discovery & Package Generation (~1:00)
- **Command**:
  ```bash
  .\.venv\Scripts\python.exe -c "from code_factory.phase2_runner import run_phase2_analysis; r = run_phase2_analysis(collect_nodes=False, write_artifacts=False); print('Viable candidates:', r.diversity.viable_count); print('Optimal 5-task set:', r.diversity.recommended_selection.selected_slugs); print('Max file Jaccard:', r.diversity.recommended_selection.max_pairwise_file_jaccard)"
  .\.venv\Scripts\harbor.exe lint output/tasks/command-aliases --json
  ```
- **On Screen**: Prints `Viable candidates: 11`, the 5 selected slugs, `Max file Jaccard: 0.0`, and `harbor lint` returning `[]` (0 findings, exit code 0).
- **Talking Points**:
  - *"Every generated task passes Harbor `0.25.0` static linting with zero findings and applies cleanly against an isolated copy of `base_commit`."*

## Beat 5 — Inspect One Generated Task Package (~0:50)
- **Command**:
  ```bash
  Get-ChildItem output\tasks\command-aliases -Recurse -File | ForEach-Object { $_.FullName }
  Get-Content output\tasks\command-aliases\task.toml
  Get-Content output\tasks\command-aliases\instruction.md -Head 25
  ```
- **On Screen**: Shows standard Harbor `0.25.0` structure (`instruction.md`, `task.toml` with `schema_version = "1.4"` and `[metadata].base_commit = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"`, `environment/Dockerfile`, `solution/solve.sh` + `solution.patch`, and `tests/Dockerfile` + `test.sh` + `grade.py` + `fail_to_pass.json` + `pass_to_pass.json` + `upstream_checksums.json` + `feature_tests/`).
- **Talking Points**:
  - *"Agent and verifier run in Harbor `separate` container mode. Agent images squash Git history to one orphan commit and exclude tests/solutions, while the verifier verifies upstream test checksums before grading."*

## Beat 6 — Show Live Harbor NOP Validation (`0.0`) (~0:45)
- **Command** *(replaying `command-aliases` `nop` into a fresh short output path, or inspecting preserved trial output)*:
  ```bash
  .\.venv\Scripts\harbor.exe run -p output/tasks/command-aliases -a nop -k 1 -o output/harbor_runs/demo-t1-nop --no-delete -y
  ```
  *(Or fast inspection of preserved run without container wait:)*
  ```bash
  Get-Content output\harbor_runs\command-aliases\nop\2026-11-26__17-35-19\command-aliases__A2bqfZH\verifier\reward.txt
  Get-Content output\harbor_runs\command-aliases\nop\2026-11-26__17-35-19\command-aliases__A2bqfZH\verifier\test_breakdown.json
  ```
- **On Screen**: Shows `reward.txt` = `0` (`rewards: {"reward": 0.0}`), `upstream_integrity_ok: true`, `pass_to_pass: 219/219 passed`, `fail_to_pass: 0/5 passed (5 failed)`.
- **Talking Points**:
  - *"With no agent changes (`nop`), all 219 regression tests pass and all 5 new feature tests fail cleanly with reward `0.0`."*

## Beat 7 — Show Live Harbor Oracle Validation (`1.0`) (~0:45)
- **Command**:
  ```bash
  .\.venv\Scripts\harbor.exe run -p output/tasks/command-aliases -a oracle -k 1 -o output/harbor_runs/demo-t1-oracle --no-delete -y
  ```
  *(Or fast inspection:)*
  ```bash
  Get-Content output\harbor_runs\command-aliases\oracle\2026-11-26__17-36-29\command-aliases__pszTPgm\verifier\reward.txt
  Get-Content output\harbor_runs\command-aliases\oracle\2026-11-26__17-36-29\command-aliases__pszTPgm\verifier\test_breakdown.json
  ```
- **On Screen**: Shows `reward.txt` = `1` (`rewards: {"reward": 1.0}`), `upstream_integrity_ok: true`, `pass_to_pass: 219/219 passed`, `fail_to_pass: 5/5 passed`.
- **Talking Points**:
  - *"With `OracleAgent` applying `solution.patch` inside the agent container and transferring only `/workspace` to a separate verifier container, all 5 feature tests and all 219 regression tests pass cleanly with reward `1.0`."*

## Beat 8 — Show Five-Task Validation Summary & Quality Gates (~0:35)
- **Command**:
  ```bash
  Get-Content output\evidence\PHASE5_VALIDATION_REPORT.md -Head 25
  .\.venv\Scripts\ruff.exe check src tests
  .\.venv\Scripts\mypy.exe src tests
  ```
- **On Screen**: Markdown matrix displaying all 5 tasks (`NOP = 0.0`, `Oracle = 1.0`, zero failures, zero skips), plus `ruff` and `mypy --strict` green.
- **Talking Points**:
  - *"Across all 5 tasks—46 feature tests and 1,233 regression checks—every single NOP trial scored 0.0, every Oracle trial scored 1.0, and we also resolved and documented a real Windows MAX_PATH staging constraint cleanly without touching any task package."*

## Beat 9 — Conclusion (~0:20)
- **Talking Points**:
  - *"The Click Coding Task Factory demonstrates how deterministic static analysis, strict test decoupling, anti-cheating container design, and live Harbor `0.25.0` verification turn an open-source codebase into an automated, reproducible benchmark suite. Thank you!"*
