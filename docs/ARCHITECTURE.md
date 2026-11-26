# Phase 0 — System Architecture: Click Coding Task Factory

## 1. Architectural Philosophy (Three-Layer Phase 7 Refactor)

The factory separates **repository-independent generation orchestration (Layer A)**, **repository-specific analysis/sandbox adapters (Layer B)**, and **pluggable feature-generation strategies (Layer C)**:

- **Layer A — Repository-Independent Generation Engine (`src/code_factory/engine.py`, `ideation/discovery.py`, `ideation/diversity.py`, `packaging/`, `validation/`)**: Owns Git integrity pinning, bug-fix exclusion & upstream novelty gates, generic AST introspection opportunity discovery (`discover_ast_extension_opportunities`), $\binom{N}{5}$ combinatorial diversity optimization, strategy-resolved specification/patch/test synthesis with zero task-slug conditionals, cross-artifact patch-independence enforcement, Harbor `0.25.0` assembly, and `nop`/`oracle` validation.
- **Layer B — Repository-Specific Adapter (`src/code_factory/adapters/base.py`, `adapters/click_adapter.py`, `adapters/click_candidates.py`)**: Encapsulates Click-only details (`SUBSYSTEM_MAP`, `tests/test_imports.py` `ALLOWED_IMPORTS`, `tests/test_info_dict.py`, Click's 11 AST detectors, and `Stage C` Linux Docker verification) behind the `RepositoryAdapter` protocol. Only `pallets/click` is supported today.
- **Layer C — Feature-Generation Strategies (`src/code_factory/strategies/`)**: Replaces core slug-keyed conditionals with `SpecStrategy`, `PatchStrategy`, `TestStrategy`, `FeatureStrategy`, and capability-based `StrategyRegistry`. Includes reusable generic LLM + structural-spec strategies (`GenericPythonSpecStrategy`, `GenericLLMPatchStrategy`, `GenericLLMTestStrategy`) that genuinely consume and validate `StructuredSpecPayload` / `StructuredPatchPayload` / `StructuredTestPayload` JSON outputs with explicit `GenerationProvenance` (`llm`, `deterministic`, `deterministic_fallback`), plus isolated Click deterministic fallback strategies (`ClickCuratedSpecStrategy`, `ClickCuratedPatchStrategy`, `ClickCuratedTestStrategy`, data in `strategies/data/click_curated_patches.json`).

---

## 2. High-Level Pipeline Architecture

```mermaid
flowchart TD
    A["1. Click Clone & Verified 40-Char Baseline Gate"] --> B["2. AST Symbol, Dependency & Test Analyzer"]
    B --> C["3. Feature Ideation, Novelty & Bug-Fix Rejection Gate"]
    C --> D["4. 5-Task Diversity Optimization Selector"]
    D --> E["5. Decoupled Spec, Patch & Independent Test Synthesis"]
    E --> F{"6. Dual-Execution Sandbox Gate"}
    F -- "Fail" --> E
    F -- "Pass" --> G["7. Harbor 0.25.x Package Builder"]
    G --> H["8. TaskConfig Schema & harbor lint Gate"]
    H --> I["9. Harbor nop (0.0) & oracle (1.0) Validation"]
    I --> J["10. Diff-Scoped Python AST Mutation Testing"]
    J -- "Score < Threshold" --> E
    J -- "Pass" --> K["11. Reproducible Evidence Bundle"]
```

---

## 3. Repository Analyzer Architecture (`pallets/click`)

### 3.1 Baseline Ingestion & Verification (`git_ops.py` + `click_adapter.py`)
1. Enforce exact target URL (`https://github.com/pallets/click`).
2. Clone cleanly into `workspace/repos/click` and check out the chosen starting ref.
3. Resolve the exact full 40-character SHA (`git rev-parse --verify HEAD^{commit}`, validated against `^[0-9a-f]{40}$`) and assert `git status --porcelain == ""`.
4. Build a clean baseline Docker container (`python:3.12-slim`, `/opt/venv` containing `flit_core` and `pytest` outside `/workspace`), editable-install `/workspace` offline (`pip install --no-build-isolation --no-deps --no-index -e /workspace`), execute Click's full test suite (`pytest`), confirm **100% pass** (with `filterwarnings = ["error"]`), and capture all default-selected node IDs via `pytest --collect-only -q` → `baseline_tests.json` (the shared `pass_to_pass.json` baseline for all 5 tasks).

### 3.2 Structural & Constraint Indexing (`repo_analyzer.py`)
- **Python AST Inventory**: Indexes all 18 modules in `src/click/` (`ClassDef`, `FunctionDef`, signatures, defaults, decorators, `__all__` exports, `ParamType` subclasses, `Command`/`Group`/`Context`/`Parameter` hooks, `HelpFormatter`, `ShellComplete`, `CliRunner`).
- **Invariant Extractors**:
  - Parses `tests/test_imports.py` (`ALLOWED_IMPORTS`) so ideation/patch synthesis knows which stdlib modules require lazy function-level imports.
  - Parses `tests/test_info_dict.py` expectations so `Command`/`Group`/`Parameter`/`ParamType` extensions preserve default `to_info_dict()` schemas.
- **Test-to-Module Map**: Maps `tests/test_*.py` suites to `src/click/*.py` files.
- **Historical Context (`<= base_commit`)**: Reads `CHANGES.md` and `git log` strictly at or before `base_commit` (never newer commits) to understand design idioms and existing capabilities.

---

## 4. Ensuring Feature Diversity, Novelty & Zero Bug Fixes

To guarantee **exact 5** substantively different, genuinely unimplemented feature tasks:

### 4.1 Bug-Fix Prohibition & Upstream Novelty Gate
Every candidate proposal is filtered through deterministic + semantic checks before synthesis:
1. **No Bug Fixes**: Rejects any proposal targeting crashes, incorrect behavior on existing inputs, error handling regressions, warnings, or typos.
2. **Net-New Capability Requirement**: Must specify a new public API surface (new parameter/option, `ParamType`, class/method, decorator argument, formatter mode, completion backend/hook, or `CliRunner` capability) or new documented behavior absent at `base_commit`.
3. **Already-Implemented / Duplication Check**: Deterministic AST symbol + keyword check across `src/click/` and `CHANGES.md` at `base_commit` rejects features, aliases, or options that already exist upstream (for example, `custom_version_option`, `PowerShellComplete`, or `Parameter.spec` if already present at `base_commit`).

### 4.2 Multi-Axis Diversity Selector (`diversity.py`)
We over-generate 12–15 viable proposals and run exact combinatorial selection (`itertools.combinations(viable, 5)`) maximizing minimum pairwise distance across 5 dimensions:
1. **Subsystem Spread**: Covers 5 distinct subsystems across Click (`core.py`/`decorators.py`, `types.py`/`parser.py`, `formatting.py`/`exceptions.py`, `shell_completion.py`/`testing.py`, `termui.py`/`utils.py`).
2. **Feature Archetype**: Enforces at least 4 distinct archetypes (e.g., validation/types, CLI parsing/resolution, help/output formatting, context/decorator lifecycle, shell completion/testing/terminal UI).
3. **API Surface Pattern**: No two tasks add the same mechanism pattern (e.g., avoid five simple boolean keyword flags).
4. **File-Footprint Separation**: Pairwise Jaccard similarity over target source files constrained to `<= 0.35`, with zero overlapping modified symbols.
5. **Difficulty Balance**: Mix of `medium` and `hard` multi-edge-case tasks (never trivial one-line wrappers).

---

## 5. Independent Testability & Decoupled Synthesis Workflow

To ensure the 5 tasks are **independently testable** and their tests do **not** leak or mirror internal implementation details of `solution.patch`:

1. **Task Self-Containment**: Every task package (`output/tasks/<slug>`) builds from the same unmodified `base_commit` in its own isolated container (`environment/Dockerfile` + `tests/Dockerfile`) with zero shared runtime state or cross-task dependencies.
2. **Stage A — Specification Authoring (`instruction.md`)**:
   - Generated from `repo_profile.json` + selected proposal (zero patch code).
   - Specifies exact public signatures, parameter names/defaults, return values, formatting output, error types (`UsageError`/`BadParameter`/`ValueError`), and numbered acceptance criteria.
3. **Stage B1 — Reference Patch Track (`solution/solution.patch`)**:
   - Generated solely from `base_commit` source + `instruction.md`.
   - Must pass `git apply --check`, `mypy`/`ruff` static checks, and 100% of `pass_to_pass` tests.
4. **Stage B2 — Independent Black-Box Test Track (`tests/feature_tests/test_<slug>.py`)**:
   - Generated **exclusively from `instruction.md` and `base_commit` public signatures** — **strictly isolated from `solution.patch`**!
   - Tests only documented public APIs/CLI behavior (using `CliRunner`, public decorators, public types), organized in clear sections matching `instruction.md` acceptance criteria, and exports exact node IDs into `tests/fail_to_pass.json`.
5. **Stage C — Dual-Execution Verification Gate**:
   - **Unpatched `base_commit`**: `pass_to_pass` 100% PASS; `fail_to_pass` 100% FAIL (with valid failure modes, never test `SyntaxError`).
   - **Patched `base_commit + solution.patch`**: `pass_to_pass` 100% PASS and `fail_to_pass` 100% PASS under `filterwarnings = ["error"]`.
   - Any contract discrepancy refines `instruction.md` explicitly (ensuring `behavior_in_task_description` and `behavior_in_tests` match) before re-running Stage C.

---

## 6. Harbor `0.25.*` Task Package Specification

### 6.1 Verified `task.toml` Template (`schema_version = "1.4"`)
Every field below matches `harbor.models.task.config:TaskConfig` from `harbor==0.25.0`:

```toml
schema_version = "1.4"
artifacts = [
    { source = "/workspace", exclude = [".git", "__pycache__", ".pytest_cache"] },
]

[task]
name = "code-factory/click-<task-slug>"
version = "1.0.0"
description = "<concise task summary>"
authors = [{ name = "Code Factory", email = "noreply@example.com" }]
keywords = ["python", "click", "feature-development", "<subsystem>"]

[metadata]
base_commit = "<40-character-git-sha>"
repository = "https://github.com/pallets/click"
difficulty = "<medium|hard>"
category = "feature_development"
tags = ["python", "click", "<archetype>"]

[verifier]
environment_mode = "separate"
timeout_sec = 600.0

[agent]
timeout_sec = 900.0

[environment]
build_timeout_sec = 600.0
os = "linux"
workdir = "/workspace"
cpus = 2
memory_mb = 4096
storage_mb = 10240
```

### 6.2 Container & Script Design
- **`environment/Dockerfile`**:
  - Installs `git` and builds `/opt/venv` (outside `/workspace`) with `flit_core`.
  - Clones `pallets/click`, checks out exact 40-char `base_commit`, strips remotes/tags and squashes to a single clean orphan commit at `base_commit` (anti-cheating: no post-`base_commit` history visible), installs Click editable into `/opt/venv` (`pip install --no-build-isolation --no-deps --no-index -e /workspace`), verifies `git status --porcelain == ""`, and never copies `tests/` or `solution/`.
- **`tests/Dockerfile`**:
  - Installs Click's base toolchain + pinned `pytest==8.4.1`, `pytest-json-ctrf==0.3.5`, and `flit_core` into `/opt/venv`, sets `WORKDIR /workspace`, and runs `COPY . /tests/` (required because `bundled_tests = True` disables automatic `/tests` upload in `separate` mode).
- **`tests/test.sh` & `tests/grade.py`**:
  - Verifies `/workspace/tests/` checksums against `/tests/upstream_checksums.json` (detects regression-test tampering).
  - Runs `pass_to_pass` tests (`pytest`) and `fail_to_pass` tests (`pytest /tests/feature_tests --rootdir=/workspace`) without aborting on failure.
  - `/tests/grade.py` validates every required ID in `/tests/pass_to_pass.json` and `/tests/fail_to_pass.json` passed with zero skips/missing nodes, writes diagnostics to `/logs/verifier/test_breakdown.json`, and writes `1` or `0` to `/logs/verifier/reward.txt`.
- **`solution/solve.sh`**:
  - Runs `cd /workspace && git apply --check /solution/solution.patch && git apply /solution/solution.patch`.

---

## 7. Proposed Project Directory Structure

```text
code-factory/
├── pyproject.toml                       # Python 3.12+ project (harbor==0.25.*, pydantic, jinja2, typer, rich, pytest)
├── README.md
├── .env.example
├── .gitignore                           # Excludes .venv/, workspace/, output/, .env, __pycache__/
├── docs/
│   ├── PROJECT_ANALYSIS.md
│   ├── ARCHITECTURE.md
│   ├── IMPLEMENTATION_PLAN.md
│   └── VALIDATION_STRATEGY.md
├── src/
│   └── code_factory/
│       ├── __init__.py
│       ├── config.py                    # Pinned pallets/click policy & paths
│       ├── git_ops.py                   # Clone, 40-char SHA verification, clean-tree & patch checks
│       ├── engine.py                    # Layer A TaskGenerationEngine (zero Click slugs)
│       ├── adapters/
│       │   ├── __init__.py
│       │   ├── base.py                  # RepositoryAdapter protocol & read_git_blob
│       │   ├── click_candidates.py      # Click AST-grounded feature detectors
│       │   └── click_adapter.py         # ClickRepositoryAdapter & Docker Stage C runner
│       ├── analyzer/
│       │   ├── __init__.py
│       │   ├── models.py                # RepoProfile, ModuleSymbols, TestInventory
│       │   ├── repo_analyzer.py         # Python AST indexer
│       │   └── test_analyzer.py         # Pytest node enumerator
│       ├── ideation/
│       │   ├── __init__.py
│       │   ├── llm_client.py            # Structured Spec/Patch/Test LLM contracts & provenance
│       │   ├── discovery.py             # Bug-Fix Gate, Novelty Verifier, generic AST & LLM ideation
│       │   └── diversity.py             # Multi-axis diversity & N-task combinatorial selector
│       ├── strategies/                  # Layer C extensible strategies & validators
│       │   ├── __init__.py
│       │   ├── base.py                  # Feature/Spec/Patch/Test protocols & StrategyRegistry
│       │   ├── patch_validator.py       # Diff path safety, ast.parse & git apply --check gate
│       │   ├── test_validator.py        # Black-box AST & patch-independence validator
│       │   ├── generic_{specs,patches,tests}.py # Generic spec + validated LLM strategies
│       │   ├── click_{specs,patches,tests}.py   # Isolated verified Click fallback strategies
│       │   ├── test_defaults.py         # Patch-blind TestStrategy registry builder
│       │   ├── defaults.py              # Default generic & Click StrategyRegistry builders
│       │   └── data/click_curated_patches.json  # Verified anchor edits for Click tasks
│       ├── synthesis/
│       │   ├── __init__.py
│       │   ├── spec_generator.py        # Strategy-routed Stage A specification facade
│       │   ├── patch_generator.py       # Strategy-routed Stage B1 patch facade
│       │   ├── test_generator.py        # Strategy-routed Stage B2 patch-isolated test facade
│       │   └── templates/               # task.toml.j2, Dockerfile.{agent,verifier}.j2, solve.sh.j2, test.sh.j2, grade.py.j2
│       ├── packaging/
│       │   ├── __init__.py
│       │   ├── harbor_builder.py        # Deterministic Harbor 0.25.x package writer (LF-enforced)
│       │   └── schema_validator.py      # TaskConfig + Task.is_valid_dir + harbor lint + anti-leakage audit
│       └── validation/
│           ├── __init__.py
│           ├── harbor_runner.py         # Runs harbor nop & oracle trials, parses result.json & logs
│           └── evidence.py              # Reproducible Phase 5 JSON & Markdown writers
│       └── phase{2,3,4,5}_runner.py     # Stage orchestrators
├── tests/                               # Unit & integration tests for the factory pipeline itself
├── workspace/                           # (gitignored) Clean Click clone & ephemeral sandboxes
└── output/
    ├── tasks/                           # 5 generated Harbor 0.25.x task packages sharing base_commit
    ├── harbor_runs/                     # Raw Harbor nop & oracle outputs (--no-delete -y)
    └── evidence/                        # Validation reports, mutation reports, summary.json
```