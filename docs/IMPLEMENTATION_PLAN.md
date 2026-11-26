# Implementation Plan (`pallets/click` + Harbor `0.25.*`)

> **Phase Status**: Phase 1 (**PASS**) and Phase 2 (**Deterministic Analysis & Feature Discovery**) implemented cleanly; Phase 3+ (LLM synthesis, reference patches, feature tests, Harbor packaging & trials) await phase approval.

---

## 1. Implementation Sequence (Phases 1–5)

### Phase 1: Environment Bootstrap & Verified Click Baseline (**COMPLETED**)
**Objective**: Verify `harbor==0.25.*`, verify Docker Linux containers, scaffold the factory workspace, clone `https://github.com/pallets/click` (`8.5.1`), lock **one** verified 40-char `base_commit` SHA, and verify Click's host baseline test suite.

1. Verified `harbor==0.25.0` inside `.venv/` (`Python 3.12.10`), plus `ruff==0.17.6`, `mypy==2.4.1`, `flit_core==4.2.0`, and `pytest==9.2.0`, with factory packaging in `pyproject.toml`.
2. Verified tooling & container preflight:
   - `.venv/Scripts/harbor.exe --version` (`0.25.0`) and `harbor task schema` (`schema_version = "1.4"`).
   - Docker Desktop `4.66.1` (`Engine 29.3.1`, `desktop-linux`, `linux/amd64`) verified via `docker version`, `docker info`, and `docker run --rm hello-world` (exit `0`).
3. Cloned `https://github.com/pallets/click` into `repositories/click`, checked out tag `8.5.1`, verified exact 40-char SHA `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` and clean Git status.
4. Created isolated Click venv (`workspace/venvs/click`, `Python 3.14.7`) via `uv sync --project repositories/click --locked` and ran host `pytest`: `2,351 passed, 107 skipped (win32 POSIX/tool skips), 31,000 deselected (-m 'not stress'), 1 xfailed` in `8.91s` (exit `0`). Linux container execution of the 107 skipped POSIX tests is deferred to Phase 3+/5 container builds.

### Phase 2: Deterministic Repository Analysis & Feature Discovery (**IMPLEMENTED**)
**Objective**: Build the deterministic repository integrity, AST analyzer, pytest structure analyzer, candidate feature discovery + novelty verifier, and combinatorial diversity selector without LLM calls or task generation.

1. Implemented `src/code_factory/config.py` and `src/code_factory/git_ops.py`:
   - `TargetRepoPolicy` (`https://github.com/pallets/click`, `8.5.1`, `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`), `FactoryPaths`, and `verify_repository_integrity()` refusing mismatched origin, wrong commit SHA, missing tag, or dirty working trees.
2. Implemented `src/code_factory/analyzer/` (`models.py`, `repo_analyzer.py`, `test_analyzer.py`):
   - AST parser across all `17` modules in `src/click/*.py`, classifying `top_level`, `TYPE_CHECKING`, and `deferred` imports, extracting public symbols, classes, methods, parameters, docstrings, subsystem boundaries, `tests/test_imports.py` `ALLOWED_IMPORTS`, `tests/test_info_dict.py` targets, `pyproject.toml`, and `CHANGES.md` history `<= base_commit`.
   - Deterministic `test_analyzer` scanning `tests/` structure (`pytest_unit`, `pytest_submodule`, `conftest`, `typing_check`) and executing read-only `pytest --collect-only -q` (`2,459` selected / `33,459` total collected / `31,000` deselected).
3. Implemented `src/code_factory/ideation/` (`models.py`, `discovery.py`, `diversity.py`) and `src/code_factory/phase2_runner.py`:
   - AST-grounded feature detectors proposing `> 5` net-new Click feature candidates paired with deterministic `BugFixProhibitionGate` and `UpstreamNoveltyVerifier` evidence checks against live Click symbols/signatures/`CHANGES.md`.
   - Combinatorial diversity analyzer computing pairwise target-file Jaccard, symbol collisions, subsystem/archetype/API-pattern spreads, and deterministic 5-task recommendation without generating tasks or patches.
4. Generated [REPOSITORY_ANALYSIS_REPORT.md](file:///c:/Users/Polak/Downloads/Projects/code-factory/docs/REPOSITORY_ANALYSIS_REPORT.md) and unit/integration tests under `tests/`.
- **Exit Gate**: Passing `ruff`, `mypy --strict`, `pytest tests/`, verified clean `repositories/click`, and complete analysis report.

### Phase 3: LLM Integration, Specification, Patch & Independent Test Synthesis
**Objective**: Integrate structured LLM generation (`ideation/llm_client.py` + `synthesis/`), finalize the 5 selected features, generate `instruction.md`, `solution/solution.patch`, and decoupled black-box feature tests (`fail_to_pass.json`), and validate dual-execution behavior inside Docker (`linux/amd64`).

1. Implement `ideation/llm_client.py` (configurable provider abstraction, never hard-coded to one vendor).
2. Implement `synthesis/spec_generator.py`, `synthesis/patch_generator.py`, and `synthesis/test_generator.py` strictly from `instruction.md` and `base_commit` public signatures.
3. Execute **Stage C Dual-Execution Gate** in Docker (`base_commit` baseline vs `base_commit + solution.patch`) using full Linux POSIX execution including `test_imports.py`, `test_info_dict.py`, and `filterwarnings = ["error"]`.
- **Exit Gate**: All 5 tasks pass dual-execution verification against the shared `base_commit`.

### Phase 4: Harbor `0.25.x` Package Assembly & Static Verification
**Objective**: Generate the 5 Harbor task directories under `output/tasks/` and pass schema, layout, anti-leakage, and `harbor lint` checks.

1. Build Jinja2 templates (`task.toml.j2`, `Dockerfile.{agent,verifier}.j2`, `solve.sh.j2`, `test.sh.j2`, `grade.py.j2`) writing LF (`\n`) files.
2. Implement `packaging/harbor_builder.py` writing all required files (`instruction.md`, `task.toml` with `[metadata].base_commit`, `environment/Dockerfile`, `solution/`, `tests/` with `fail_to_pass.json`, `pass_to_pass.json`, `upstream_checksums.json`, and `feature_tests/`).
3. Implement `packaging/schema_validator.py`:
   - `TaskConfig.model_validate_toml(...)` and `Task.is_valid_dir(...)`.
   - `harbor lint <task_dir> --json` (must exit `0` with `[]` findings).
   - Anti-cheating audit (no `tests/` or `solution/` in agent image, no post-`base_commit` git history, no invented `task.toml` fields).
- **Exit Gate**: All 5 task packages pass schema validation, anti-leakage audit, and `harbor lint`.

### Phase 5: Harbor `nop`/`oracle` Validation, Mutation Testing & Evidence Bundle
**Objective**: Run official Harbor `nop` and `oracle` trials, run diff-scoped Python AST mutation testing, execute factory unit tests, and emit reproducible evidence.

1. Implement `validation/harbor_runner.py` executing:
   - `harbor run -p <task_dir> -a nop -k 1 -o <out_dir>/baseline --no-delete -y`
   - `harbor run -p <task_dir> -a oracle -k 1 -o <out_dir>/oracle --no-delete -y`
2. Implement `validation/mutation_engine.py` (diff-scoped AST & hunk mutators achieving `>= 85%` valid-mutant kill rate, augmenting weak tests and re-validating if below threshold).
3. Implement `validation/evidence.py` and factory test suite (`pytest tests/`).
- **Exit Gate**: All 5 tasks independently verified with `nop == 0.0`, `oracle == 1.0`, `harbor lint == 0`, mutation score `>= 85%`, and preserved Harbor logs under `output/harbor_runs/` + `output/evidence/`.

---

## 2. Deterministic Data Contracts

- `RepoProfile`: `repo_url`, `base_commit` (40-char hex), `python_version`, `modules`, `allowed_imports`, `baseline_tests`.
- `FeatureProposal`: `slug`, `title`, `subsystem`, `archetype`, `target_files`, `new_public_api`, `is_bug_fix: Literal[False]`, `rationale`, `acceptance_criteria`.
- `SynthesizedTaskArtifacts`: `proposal`, `instruction_md`, `solution_patch`, `feature_test_files`, `fail_to_pass_ids`, `pass_to_pass_ids`.
- `HarborValidationRecord`: `task_slug`, `base_commit`, `lint_findings_count`, `nop_reward`, `nop_exception`, `oracle_reward`, `oracle_exception`, `nop_breakdown`, `oracle_breakdown`, `mutation_score`.

---

## 3. Technical Risk Register

| Risk | Mitigation |
|---|---|
| **Click `test_light_imports` fails on new top-level import** | Enforced during Stage B1 (`pytest tests/test_imports.py`); non-allowlisted stdlib imports placed lazily inside functions. |
| **Click `filterwarnings = ["error"]` fails on warning in plugin/test** | Verified explicitly in Phase 1 (`pytest-json-ctrf` compatibility check) and Stage C. |
| **Harbor `separate` mode loses workspace edits or hits symlink issues** | `/opt/venv` stored outside `/workspace`; `artifacts = [{ source = "/workspace", exclude = [".git", "__pycache__", ".pytest_cache"] }]`. |
| **`tests/Dockerfile` skips runtime `/tests` upload (`bundled_tests=True`)** | `tests/Dockerfile` explicitly executes `COPY . /tests/` and installs pinned `pytest` + `pytest-json-ctrf`. |
| **`test.sh` aborts before writing `reward.txt` on `nop` failure** | Test commands run without `set -e` abort; `/tests/grade.py` always emits `/logs/verifier/reward.txt` (`1` or `0`). |
| **Agent weakens upstream `tests/test_*.py` to cheat `pass_to_pass`** | `/tests/upstream_checksums.json` baked inside verifier image checks upstream `tests/` integrity before grading. |
