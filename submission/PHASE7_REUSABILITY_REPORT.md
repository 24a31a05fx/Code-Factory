# Phase 7 — Reusable Task-Generation Architecture Report

- **Target Repository**: `https://github.com/pallets/click` (`8.5.1`)
- **Pinned Base Commit**: `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- **Harbor Version**: `0.25.0`
- **Code Quality Compliance**: Phase 7 baseline verified `ruff check src tests` clean, `mypy --strict src tests` (`59` source files, no issues), AST complexity $\le 10$ & length $\le 80$ lines across all Phase 7 source modules, `pytest tests` (`43 passed`). Phase 7.2 adds real subprocess runtime tests (`tests/test_runtime_integration.py`), yielding `mypy` (`60` source files, no issues) and `pytest tests` (`45 passed`).

---

## 1. Original Architectural Weakness

The pre-Phase-7 compliance audit ([`submission/FINAL_COMPLIANCE_AUDIT.md`](FINAL_COMPLIANCE_AUDIT.md)) identified two critical weaknesses in the generation core:
1. **Tight Slug Coupling**: `ideation/discovery.py` (`discover_feature_candidates`), `synthesis/spec_generator.py` (`_build_blueprints`), `synthesis/patch_generator.py` (`_PATCH_BUILDERS`), `synthesis/test_generator.py` (`_TEST_TEMPLATES`), and `phase3_runner.py` were tightly coupled to Click's five shortlist task slugs. Unseen candidates raised `KeyError`, and monolithic builder functions exceeded complexity/length thresholds.
2. **Discarded LLM Responses**: When `llm_client` was configured, `patch_generator.py` and `test_generator.py` invoked `llm_client.generate_text(...)`, discarded the returned text (`_, provenance = ...`), claimed `llm_guided:...`, and still executed static deterministic Click builders.

---

## 2. Changes Implemented & Before-vs-After Architecture

### Before (Pre-Phase 7)
```text
phase3_runner ─▶ spec_generator (_build_blueprints[slug])
              ─▶ patch_generator (_PATCH_BUILDERS[slug], LLM output discarded)
              ─▶ test_generator (_TEST_TEMPLATES[slug], LLM output discarded)
              ─▶ click_adapter (Stage C)
```

### After (Three-Layer Architecture)
```text
Layer A — Repository-Independent Engine
  TaskGenerationEngine (src/code_factory/engine.py)
  Generic Discovery & Gates (ideation/discovery.py, ideation/diversity.py)
        │                          │
        ▼ Layer B                  ▼ Layer C
RepositoryAdapter            StrategyRegistry (strategies/base.py)
  ├─ ClickRepositoryAdapter    ├─ GenericPythonSpecStrategy (offline + LLM)
  └─ click_candidates.py       ├─ GenericLLMPatchStrategy + patch_validator
                               ├─ GenericLLMTestStrategy + test_validator
                               └─ Isolated Click Curated Fallbacks (click_{specs,patches,tests}.py)
```

---

## 3. New Reusable Interfaces and Strategies

| Layer | Module | Role & Interface |
| :---: | :--- | :--- |
| **Layer A** | [`src/code_factory/engine.py`](../src/code_factory/engine.py) | `TaskGenerationEngine` orchestrating repository analysis, candidate gating, diversity selection, strategy resolution (`SpecStrategy`, `PatchStrategy`, `TestStrategy`), cross-artifact private-symbol independence checks, and optional sandbox execution with **zero Click task-slug conditionals**. |
| **Layer A** | [`src/code_factory/ideation/llm_client.py`](../src/code_factory/ideation/llm_client.py) | Adds structured JSON validation contracts (`StructuredSpecPayload`, `StructuredPatchPayload`, `StructuredTestPayload`) and `GenerationProvenance` (`stage`, `strategy_id`, `mode`, `provider`, `model`, `fallback_reason`, `prompt_chars`, `response_chars`). |
| **Layer A** | [`src/code_factory/ideation/discovery.py`](../src/code_factory/ideation/discovery.py) | Separates generic bug-fix/novelty gates, adds `discover_ast_extension_opportunities()` for generic Python AST discovery, and supports gated `StructuredCandidatesPayload` LLM discovery. |
| **Layer B** | [`src/code_factory/adapters/base.py`](../src/code_factory/adapters/base.py), [`click_adapter.py`](../src/code_factory/adapters/click_adapter.py), [`click_candidates.py`](../src/code_factory/adapters/click_candidates.py) | `RepositoryAdapter` protocol encapsulating Click AST mappings (`SUBSYSTEM_MAP`, `ALLOWED_IMPORTS`, `test_info_dict.py`), Click's 11 candidate detectors, and Stage C Linux Docker validation. |
| **Layer C** | [`src/code_factory/strategies/base.py`](../src/code_factory/strategies/base.py) | `SpecStrategy`, `PatchStrategy`, `TestStrategy`, `FeatureStrategy`, `StrategyRegistry`, `StrategyNotFoundError`, and `ArtifactValidationError`. |
| **Layer C** | [`strategies/patch_validator.py`](../src/code_factory/strategies/patch_validator.py), [`test_validator.py`](../src/code_factory/strategies/test_validator.py) | Validates patch diffs (`ast.parse`, file-scope safety, no `tests/` or `.git/` edits, clean `git apply --check`) and feature test independence (AST compile, non-empty `test_*`, forbids `patch_generator`/`solution.patch`/private patch internals). `test_validator.py` & `test_generator.py` maintain zero imports from patch modules. |
| **Layer C** | [`strategies/generic_specs.py`](../src/code_factory/strategies/generic_specs.py), [`generic_patches.py`](../src/code_factory/strategies/generic_patches.py), [`generic_tests.py`](../src/code_factory/strategies/generic_tests.py) | Generic spec builder working offline on any `FeatureCandidate`, plus LLM patch/test consumers validating outputs cleanly before acceptance. |
| **Layer C (Fallback)** | [`strategies/click_specs.py`](../src/code_factory/strategies/click_specs.py), [`click_patches.py`](../src/code_factory/strategies/click_patches.py), [`click_tests.py`](../src/code_factory/strategies/click_tests.py), [`data/click_curated_patches.json`](../src/code_factory/strategies/data/click_curated_patches.json) | Preserves byte-for-byte deterministic solutions for Click's 5 verified features strictly behind `StrategyRegistry` as isolated Click fallbacks. |

---

## 4. Proof of Reusability, LLM Consumption, Fallback & Runtime Execution

Implemented in [`tests/test_reusable_strategy_and_llm.py`](../tests/test_reusable_strategy_and_llm.py) (pipeline orchestration, validators & mocked LLM doubles) and [`tests/test_runtime_integration.py`](../tests/test_runtime_integration.py) (real subprocess `pytest` verification):

1. **Mocked Pipeline Orchestration on Unseen Non-Click Repo (`tests/test_reusable_strategy_and_llm.py`)**: `test_pluggable_strategy_handles_unseen_candidate_without_core_slug_checks` creates an isolated standalone Git Python repository (`greeter_repo`), registers custom `FeatureStrategy` (`_CustomSalutationStrategy`), and runs `TaskGenerationEngine.run_pipeline(...)` without touching `engine.py`. **Clarification**: `_DummyRepoAdapter` returns a synthetic `RepoProfile` and a mocked `mock_sandbox` `StageCValidationReport` — it proves orchestration and strategy resolution, not subprocess `pytest` execution.
2. **Real Subprocess Runtime Integration (`tests/test_runtime_integration.py`)**: `test_greeter_repo_real_subprocess_runtime_integration` uses genuine AST/pytest collection, `GenericPythonSpecStrategy`, registered patch/test strategies, and `_RealSubprocessRepoAdapter` to run real `pytest` subprocesses on clean cloned copies of `greeter_repo`: baseline regression passes (`2/2`, exit `0`), baseline feature tests fail for missing `salutation` (`0/3` passed, exit `1`, `TypeError`), post-`git apply` feature tests pass (`3/3`, exit `0`), and regression tests remain green (`2/2`, full suite `5/5`, exit `0`). Separately, `test_generic_offline_registry_reports_missing_patch_and_test_capability` proves `build_generic_strategy_registry()` raises `StrategyNotFoundError` at patch/test synthesis when offline without an LLM.
3. **Real Mocked LLM Consumption (`file_updates` & `unified_diff`)**: Runs `TaskGenerationEngine.synthesize_task` using `build_generic_strategy_registry()` (zero Click strategies) and `_RoutedMockLLMClient`, confirming `spec_generator`, `patch_generator`, and `test_generator` actually parse and incorporate returned LLM specs, patches (both `file_updates` and `unified_diff`), and tests, recording `GenerationProvenance(mode="llm", provider="mock_llm", model="mock-model-v1")`.
4. **Validation Rejections (Unsafe Patches & Coupled Tests)**:
   - Rejects Python syntax errors inside valid unified diffs via `ast.parse` on patched temp trees.
   - Rejects patches modifying `tests/` or files outside `relevant_modules`, plus non-applying diffs (`git apply --check`).
   - Rejects tests referencing `/solution/solution.patch`, importing `patch_generator`, or importing a newly introduced private helper (`_normalize_salutation`) from a mocked LLM patch (`ArtifactValidationError`).
5. **Honest Deterministic Fallback Provenance**: When configured LLM calls return malformed JSON, broken Python syntax, or leaky imports on a Click candidate, invalid LLM outputs are rejected cleanly and fallback executes ONLY when allowed (`allow_fallback=True`), recording `mode="deterministic_fallback"` and exact `fallback_reason` while `provider` remains `None`. Passing `allow_fallback=False` raises loudly instead of falling back silently.

---

## 5. Validation & Preserved Package Integrity Results

All verification checks ran cleanly after the final code edit:

| Check | Result | Observed Evidence |
| :--- | :---: | :--- |
| **`ruff check src tests`** | **PASS** | `All checks passed!` (exit `0`) |
| **`mypy src tests` (Phase 7)** | **PASS** | `Success: no issues found in 59 source files` (exit `0`; `60` files after Phase 7.2 `test_runtime_integration.py`) |
| **AST Function Complexity & Size** | **PASS** | `AST_LIMITS_OK=True` — zero Phase 7 functions exceed `complexity <= 10` or `80` lines |
| **`pytest tests` (Phase 7 -> 7.2)** | **PASS** | Phase 7: `43 passed` (`37` prior + `6` orchestration/LLM/validator tests); Phase 7.2: `45 passed` (`+2` real subprocess tests in `tests/test_runtime_integration.py`) |
| **`harbor lint --json` (5 Tasks)** | **PASS** | All `5` task directories under `output/tasks/` exited `0` with `[]` findings |
| **Phase 2 Dry Run** | **PASS** | Selected exact 5 diverse slugs (`cli-runner-scripted-prompts-and-helpers`, `command-aliases`, `duration-param-type`, `env-color-standards`, `indeterminate-progressbar-spinner`) |
| **Task Package Parity & Commit Pin** | **PASS** | `TASK_PACKAGES_UNCHANGED_AND_PARITY_VERIFIED=True`; all `task.toml` `[metadata].base_commit == cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`; regenerated specs/patches/tests match `output/tasks/` byte-for-byte |
| **Click Repo Cleanliness** | **PASS** | `repositories/click` HEAD = `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`, `git status --porcelain` empty |
| **Original Phase 5 Evidence & Zip Archive** | **PASS** | Original Phase 5 runs remain untouched (`PHASE5_EVIDENCE_UNTOUCHED=True`: `all_passed=True`, 5 NOP = `0.0`, 5 Oracle = `1.0`, **not rerun post-Phase-7**); `output/code-factory-submission.zip` unmodified (`8,412,281` bytes) |

---

## 6. Remaining Limitations & Honest Assessment

- **Satisfies Reusable Strategy Requirement for Python Task Engines?**: **Yes (for Layer A/C architecture, Python repos, pluggable strategies, and validated structured LLM pipelines)**. Core orchestration, novelty/bug-fix gates, combinatorial diversity, Harbor packaging, and LLM validation operate cleanly without task-slug conditionals.
- **What Remains Click-Specific**: `ClickRepositoryAdapter` (`SUBSYSTEM_MAP`, `ALLOWED_IMPORTS`, `test_info_dict.py`, `click_candidates.py`), Harbor `task.toml.j2` / Docker templates (`flit_core`, `pytest`, `pyproject.toml`), `phase4_runner.py` (`collect_linux_passing_p2p_by_file`), `"## Relevant Click Modules"` heading in `generic_specs.py`, and the deterministic curated fallbacks in `strategies/click_{specs,patches,tests}.py` used when running completely offline (`DisabledLLMClient`) for Click 8.5.1.
- **What Is Not Yet Implemented**:
  - Offline generic patch and test synthesis without an LLM (`build_generic_strategy_registry()` with `DisabledLLMClient` raises `StrategyNotFoundError` cleanly rather than synthesizing arbitrary patches/tests offline).
  - `zod` (TypeScript) and `jsoncpp` (C++) repository adapters remain unimplemented.
  - External LLM synthesis has been proven against mocked structured `LLMClient` test doubles rather than live hosted LLM APIs.
  - Optional Tier 4 AST mutation testing remains unimplemented.
  - `output/code-factory-submission.zip` was intentionally left untouched during Phases 7–7.2 and would need to be rebuilt for final archive distribution.
