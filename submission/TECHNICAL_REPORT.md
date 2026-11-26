# Technical Report — Click Coding Task Factory

## 1. Executive Architecture

The **Click Coding Task Factory** is engineered around a strict separation between **deterministic verification infrastructure** and **task-content synthesis**. Rather than letting free-form generation emit untested repositories or fragile grading scripts, every pipeline boundary enforces a schema-checked, container-verified contract:

```text
Pinned Click 8.5.1 (cf19179e...)
  └─▶ Phase 2: AST Symbol/Invariant Indexing + Bug-Fix & Novelty Gates + Combinatorial Diversity (C(11,5))
        └─▶ Phase 3: Stage A (Spec) ──┬─▶ Stage B1 (Reference Patch)
                                      └─▶ Stage B2 (Black-Box Tests, patch-blind)
                                            └─▶ Stage C: Dual-Execution Docker Verification
                                                  └─▶ Phase 4: Harbor 0.25.0 Packaging + Schema & Lint Gates
                                                        └─▶ Phase 5: Live Harbor NOP (0.0) & Oracle (1.0) Trials
```

---

## 2. Repository Analysis & Invariant Discovery

Phase 2 (`src/code_factory/analyzer/`) performs a read-only inspection of `https://github.com/pallets/click` strictly at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (tag `8.5.1`), refusing any mismatched origin, wrong commit SHA, missing tag, or dirty working tree (`git_ops.py:verify_repository_integrity`).

### Structural & Policy Extraction (`repo_analyzer.py`, `test_analyzer.py`)
- **Full AST Inventory**: Parses all **17** Python source modules under `src/click/`, extracting classes, methods, functions, parameter lists/defaults, docstrings, `__all__` exports, and subsystem dependency graphs across **11** subsystems (`core_runtime`, `decorators`, `exceptions`, `formatting`, `parameter_types`, `parser`, `public_api_root`, `shell_completion`, `terminal_ui`, `testing_harness`, `utilities_compat`).
- **Import Invariant Detection (`tests/test_imports.py`)**: Extracts the strict `ALLOWED_IMPORTS` set (26 cross-platform stdlib modules plus 5 Windows-only modules). Because Click enforces zero unintended top-level imports during `import click`, generated features must use allowlisted modules or deferred imports.
- **`to_info_dict()` Schema Guard (`tests/test_info_dict.py`)**: Catalogs 23 protected Click classes/functions (`Command`, `Group`, `Option`, `Parameter`, `ParamType`, etc.) whose default `to_info_dict()` keys must stay unchanged when new features are unused.
- **Warning & Pytest Policy (`pyproject.toml`)**: Captures `filterwarnings = ["error"]` and `addopts = "-m 'not stress'"`, along with `33,459` collected test nodes (`2,459` default-selected, `31,000` deselected `@pytest.mark.stress`).

---

## 3. Feature Novelty Verification & Bug-Fix Exclusion

To ensure generated tasks are **net-new features** rather than bug fixes or already-implemented capabilities (`src/code_factory/ideation/discovery.py`):

1. **Bug-Fix Prohibition Gate (`evaluate_bug_fix_gate`)**:
   - Rejects any candidate where `is_bug_fix=True` or `proposal_kind != "net_new_feature"`.
   - Scans titles, summaries, rationales, and acceptance criteria against regex rules prohibiting bug-fix, regression, crash-fix, fix-defect, refactor-only, and cleanup-only framing.
   - Requires non-empty `new_public_api` declarations and at least 3 testable acceptance criteria.
2. **Upstream Novelty Proof (`verify_candidate_novelty`)**:
   - Indexes every module symbol, class attribute, method, and function in `RepoProfile`.
   - Checks proposed symbols (`symbol_checks`), constructor/method parameters (`parameter_checks`), source terms (`_search_source_terms` with word-boundary regex across `src/click/*.py`), and release notes (`_search_changes_terms` against `CHANGES.md` $\le$ `base_commit`).
   - All **11** discovered candidates passed with `0` existing symbol, parameter, source, or `CHANGES.md` hits.

---

## 4. Combinatorial Task Diversity Selection

Over-generating 11 viable feature candidates enables deterministic combinatorial optimization over $\binom{11}{5} = 462$ candidate 5-tuples (`src/code_factory/ideation/diversity.py`):

- **Hard Constraints**:
  - $\ge 5$ distinct Click subsystems
  - $\ge 4$ distinct feature archetypes and API surface patterns
  - `0` overlapping modified target symbols across any pair
  - Maximum pairwise target-file Jaccard similarity $\le 0.35$
  - Mixed `medium` and `hard` difficulty spread
- **Scoring & Outcome**: `185` subsets satisfied all constraints. The optimal recommended set scored `38.5` with **zero file or symbol overlap (`max_pairwise_file_jaccard = 0.0000`)**, **5 distinct subsystems**, **5 distinct archetypes**, **5 distinct API patterns**, and **1 hard + 4 medium** tasks:
  1. `command-aliases` (`core_runtime`, `src/click/core.py`, `hard`)
  2. `duration-param-type` (`parameter_types`, `src/click/types.py`, `src/click/__init__.py`, `medium`)
  3. `indeterminate-progressbar-spinner` (`terminal_ui`, `src/click/termui.py`, `src/click/_termui_impl.py`, `medium`)
  4. `env-color-standards` (`utilities_compat`, `src/click/globals.py`, `src/click/_compat.py`, `medium`)
  5. `cli-runner-scripted-prompts-and-helpers` (`testing_harness`, `src/click/testing.py`, `medium`)

---

## 5. Three-Layer Reusability, Strategies & LLM Provenance

Following the Phase 7 architectural refactor, synthesis is organized into three explicit layers:

### Layer A (`engine.py`, `ideation/`, `packaging/`, `validation/`)
- `TaskGenerationEngine` depends only on the abstract `RepositoryAdapter` and `StrategyRegistry` interfaces and contains **zero Click task-slug conditionals**.
- `discover_ast_extension_opportunities()` inspects any Python `RepoProfile` dynamically for extension opportunities alongside adapter-supplied detectors, enforcing `evaluate_bug_fix_gate` and `verify_candidate_novelty` across every proposal.

### Layer B (`adapters/base.py`, `adapters/click_adapter.py`, `adapters/click_candidates.py`)
- `RepositoryAdapter` isolates repository-specific AST heuristics (`SUBSYSTEM_MAP`, `ALLOWED_IMPORTS`, `test_info_dict.py`), candidate detectors, and Stage C Docker execution inside `ClickRepositoryAdapter`.
- **Single Verified Repository Today**: Only `pallets/click` is implemented and tested with full Docker Stage C + Harbor packages; TypeScript (`zod`) and C++ (`jsoncpp`) adapters are not yet built.

### Layer C (`strategies/` & `ideation/llm_client.py`)
- `SpecStrategy`, `PatchStrategy`, `TestStrategy`, and `FeatureStrategy` compose through a capability-based `StrategyRegistry`.
- **Generic Reusable Strategies**:
  - `GenericPythonSpecStrategy`: Builds structured `TaskSpecification` + `instruction.md` for **any** `FeatureCandidate` + `RepoProfile` offline, with optional LLM refinement (`StructuredSpecPayload`).
  - `GenericLLMPatchStrategy`: Consumes `StructuredPatchPayload` JSON (`file_updates` or `unified_diff`) when an LLM client is configured, runs `validate_patch_candidate` (AST `ast.parse`, file-scope boundary check, no `tests/` tampering, clean `git apply --check`), and records `GenerationProvenance(mode="llm")`.
  - `GenericLLMTestStrategy`: Strictly isolated from patch modules; consumes `StructuredTestPayload` JSON purely from `TaskSpecification` and `RepoProfile`, validates syntax, non-empty `test_*` functions, and black-box patch-independence (`validate_feature_tests_candidate`), and rejects any tests referencing `solution.patch` or newly added patch private helpers.
- **Runtime Verification vs. Mocked Pipeline Tests**:
  - `tests/test_reusable_strategy_and_llm.py` verifies strategy resolution, validator rejections, fallback provenance, and mocked `LLMClient` consumption on a synthetic `greeter_repo` using `_DummyRepoAdapter` (`mock_sandbox`, without running `pytest` subprocesses).
  - Phase 7.2 adds [`tests/test_runtime_integration.py`](../tests/test_runtime_integration.py), executing real `pytest` subprocesses before and after `git apply` on clean `greeter_repo` clones (`2/2` P2P pass before and after patch; `0/3` F2P fail at baseline with `TypeError`, `3/3` F2P pass post-patch; `5/5` full suite pass), and confirming explicitly that `build_generic_strategy_registry()` raises `StrategyNotFoundError` at patch/test synthesis when offline without an LLM.
  - Phase 7 verified `ruff` (`passed`), `mypy` (`59` source files, no issues), and `pytest` (`43 passed`); Phase 7.2 verified `ruff` (`passed`), `mypy` (`60` source files, no issues), and `pytest` (`45 passed`). The 10 Harbor `nop`/`oracle` trials remain the original Phase 5 validations and were **not rerun** post-Phase-7.
- **Deterministic Offline & Fallback Behavior**:
  - `DisabledLLMClient` remains the default (requiring zero external API keys).
  - Verified Click 8.5.1 anchor builders (`strategies/data/click_curated_patches.json`), blueprints (`click_specs.py`), and black-box suites (`click_tests.py`) live solely behind `ClickCurated*Strategy` as deterministic offline implementations and fallback handlers.
  - Whenever a configured LLM call raises an error, returns malformed JSON, or fails AST/apply/independence validation, the engine rejects the invalid output and records explicit `GenerationProvenance(mode="deterministic_fallback", fallback_reason=...)` — never falsely reporting `"llm"` provenance.

---

## 6. Decoupled Synthesis & Stage C Dual-Execution Verification

Synthesis enforces strict information boundaries (`src/code_factory/engine.py` & `phase3_runner.py`):
- **Stage A (`spec_generator.py`)**: Resolves a `SpecStrategy` to generate `TaskSpecification` and `instruction.md` from `FeatureCandidate` + `RepoProfile`.
- **Stage B1 (`patch_generator.py`)**: Resolves a `PatchStrategy` using unmodified Git blobs at `base_commit` + `instruction.md`, enforcing AST validity and `git apply --check` in an isolated temporary Git repository.
- **Stage B2 (`test_generator.py`)**: Resolves a `TestStrategy` receiving **only** `TaskSpecification` and `RepoProfile` — `test_generator.py` and `strategies/{generic_tests,click_tests,test_validator,test_defaults}.py` are verified by AST import tests to share zero imports with patch generation.
- **Stage C (`click_adapter.py:run_stage_c_dual_execution`)**: Builds Linux Docker image `code-factory-click-stage-c:cf19179e8e2f` (`python:3.12-slim`) and runs four checks per task:
  1. Unpatched baseline `pass_to_pass` -> 100% PASS
  2. Unpatched baseline `fail_to_pass` -> 100% FAIL
  3. Patched `pass_to_pass` -> 100% PASS
  4. Patched `fail_to_pass` -> 100% PASS (plus full Click suite check: `2,434 passed, 0 failed` per patched task)

---

## 7. Harbor `0.25.0` Packaging & Docker Isolation

`src/code_factory/packaging/harbor_builder.py` renders six LF-normalized Jinja2 templates (`src/code_factory/synthesis/templates/`):

1. **`task.toml` (`schema_version = "1.4"`)**:
   - Configures `[verifier].environment_mode = "separate"`, `artifacts = [{ source = "/workspace", exclude = [".git", "__pycache__", ".pytest_cache"] }]`, `[metadata].base_commit = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"`, and `[metadata].repository = "https://github.com/pallets/click"`.
2. **Agent Container (`environment/Dockerfile`)**:
   - Uses pinned `python:3.12-slim` digest, creates `/opt/venv` **outside `/workspace`** (preventing artifact transfer symlink stripping in Harbor `separate` mode), clones `pallets/click`, checks out `base_commit`, deletes `.git` and re-initializes a single clean orphan commit (anti-cheating: prevents `git log` inspection of future commits), editable-installs Click offline (`--no-build-isolation --no-deps --no-index -e /workspace`), and contains **zero** `/tests` or `/solution` files.
3. **Verifier Container (`tests/Dockerfile`)**:
   - Installs `pytest==9.2.0`, `pytest-json-ctrf==0.6.5`, and `flit_core==3.12.0` at build time (satisfying `LintRule.VERIFIER_RUNTIME_INSTALL`), editable-installs Click metadata into `/opt/venv`, clears `/workspace/*` so only Harbor-transferred `/workspace` artifacts are graded, and executes `COPY . /tests/` (required because `bundled_tests = True` disables runtime `/tests` upload in Harbor `separate` mode).
4. **Static Verification (`schema_validator.py`)**:
   - Validates `TaskConfig.model_validate_toml`, `Task.is_valid_dir`, LF endings, manifest disjointness & completeness, fresh-base `git apply --check`, cross-task isolation, anti-leakage checks, Docker image builds (`10/10`), and `harbor lint --json` (`0` findings on all 5 packages).

---

## 8. Original Phase 5 NOP/Oracle Verification & Reward Contract

In Harbor `separate` mode (original Phase 5 trials preserved intact and **not rerun** after Phases 7–7.2):
- **`nop` Agent**: Executes no changes on `/workspace`, leaving Click at clean `base_commit`.
- **`oracle` Agent**: Uploads `solution/` to `/solution` and runs `solve.sh` (`git apply --check /solution/solution.patch && git apply /solution/solution.patch`).
- **Grader (`tests/test.sh` + `tests/grade.py`)**:
  - Computes SHA-256 checksums of `/workspace/tests/` against build-time `/tests/upstream_checksums.json` to detect any tampering with regression tests.
  - Invokes `pytest` for both `pass_to_pass` and `/tests/feature_tests/` with `|| true` so baseline test failures do **not** abort `test.sh` before reward generation (avoiding `RewardFileNotFoundError`).
  - Parses both CTRF JSON outputs in `grade.py`, enforces `upstream_integrity_ok == True`, verifies zero failed/skipped/missing IDs in `pass_to_pass.json` and `fail_to_pass.json`, writes `/logs/verifier/test_breakdown.json`, and emits scalar `1` or `0` to `/logs/verifier/reward.txt` (compatible with Harbor's `Verifier` parser).

---

## 9. Security, Reliability, and Reproducibility

- **No Host Mutation**: `repositories/click` remained completely clean (`git status --porcelain == ""`) at `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` across every phase.
- **Anti-Cheating Enforcement**:
  - Orphan Git initialization hides post-`base_commit` upstream Git history in agent containers.
  - Agent images exclude `tests/` and `solution/`.
  - Upstream `tests/` checksums baked inside the verifier image catch agent modifications to existing Click tests.
- **Reproducible Logs & Evidence**: All 5 task packages, all 10 valid Harbor trial directories (`--no-delete -y`), and all 3 initial failed Windows host staging attempts are preserved intact under `output/` and cross-referenced in `output/evidence/`.

---

## 10. Known Limitations & Future Improvements

1. **Windows Host `MAX_PATH` Sensitivity in Harbor Artifact Staging**: Harbor extracts agent `/workspace` artifacts back to a temporary staging directory under the `-o` job output directory on Windows hosts. Long task slugs combined with deep trial paths triggered `[WinError 206]`/`FileNotFoundError` until `phase5_runner.py` allocated compact `t{i}-{mode}` output directories. Enabling Windows `LongPathsEnabled` or running on a Linux/macOS host eliminates path-depth sensitivity completely.
2. **Optional AST Mutation Testing Deferred**: `docs/VALIDATION_STRATEGY.md` and `docs/IMPLEMENTATION_PLAN.md` specify an optional Tier 4 diff-scoped AST mutation engine (`mutation_engine.py`, target $\ge 85\%$ kill rate). That tier was not implemented or executed within the approved Phases 1–5 scope and remains a clear Phase 6+ enhancement to quantify `fail_to_pass` assertion strength empirically.
3. **Offline Fallback Curated Builders vs. Live External LLM Runs**: The Phase 7 refactor eliminated discarded LLM stubs and introduced real structured LLM payload consumption (`StructuredPatchPayload` / `StructuredTestPayload`), generic spec generation (`GenericPythonSpecStrategy`), and `StrategyRegistry` extensibility. Phase 7.2 added real subprocess `pytest` verification on `greeter_repo` and explicitly confirmed that offline generic patch/test synthesis without an LLM raises `StrategyNotFoundError`. However, live end-to-end inference against a hosted external LLM API has **not** been executed (LLM paths are tested only via mocked `LLMClient` test doubles), the `5` verified `output/tasks/` packages and `10` Harbor trials remain the original Phase 4–5 offline outputs, and adding `zod` or `jsoncpp` requires language-specific AST/test/Docker adapters.
4. **Network Dependency During Docker Image Build**: Agent and verifier `Dockerfile` templates clone `https://github.com/pallets/click.git` during `docker build` (not during agent or verifier runtime). An offline air-gapped Docker build environment would require vendoring the pinned bare Git archive inside build contexts.
5. **CLI Wrapper Entrypoint**: Pipeline stages run via Python module functions (`code_factory.phase{2,3,4,5}_runner`); adding a unified `typer` CLI entrypoint (`code-factory run`) would streamline single-command execution for end users.
