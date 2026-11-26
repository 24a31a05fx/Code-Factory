# Click Coding Task Factory (`Innodata AI Hackathon — Track 1`)

An automated, Harbor `0.25.0`-compatible **Coding Task Factory** built in Python that inspects a single pinned commit of **`pallets/click`**, discovers five genuinely novel, non-overlapping **feature-development** tasks, synthesizes decoupled specifications, reference patches, and black-box tests, packages each task into isolated Linux Docker containers, and validates every package with live Harbor `nop` (`0.0`) and `oracle` (`1.0`) trials.

---

## Problem Statement

Benchmarking coding agents requires self-contained, reproducible engineering tasks where:
1. All tasks share a clean, verifiable starting commit where upstream tests already pass.
2. Tasks represent realistic net-new feature development—strictly excluding bug fixes, crash fixes, or already-implemented capabilities.
3. Feature tests evaluate public behavior without leaking internal patch structure and fail cleanly at baseline (`nop == 0.0`) while passing completely with the reference solution (`oracle == 1.0`).
4. Agents cannot tamper with upstream tests or inspect post-baseline Git history.

This project implements an end-to-end deterministic pipeline with optional configurable LLM integration that produces **five** independent, verified Harbor `0.25.0` feature-development task packages from `pallets/click`.

---

## Target Repository & Pinned Baseline

- **Approved Repository**: `https://github.com/pallets/click`
- **Release Tag**: `8.5.1`
- **Pinned `base_commit`**: `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- **Generated Task Packages (`output/tasks/`)**:
  1. `command-aliases` — First-class command and group aliases (`core_runtime`, `hard`)
  2. `duration-param-type` — Human-readable `click.Duration` `ParamType` (`parameter_types`, `medium`)
  3. `indeterminate-progressbar-spinner` — Indeterminate `spinner` mode for `click.progressbar` (`terminal_ui`, `medium`)
  4. `env-color-standards` — `NO_COLOR` and `FORCE_COLOR` policy support (`utilities_compat`, `medium`)
  5. `cli-runner-scripted-prompts-and-helpers` — `CliRunner` scripted `prompt_responses` and `Result.clean_*` ANSI-stripped views (`testing_harness`, `medium`)

---

## Technology Stack

- **Language & Runtime**: Python `3.12+` (`3.12.10` verified)
- **Task Framework**: Harbor `0.25.0` (`harbor>=0.25.0,<0.26.0`, `schema_version = "1.4"`)
- **Container Runtime**: Docker (`linux/amd64`, verified on Docker Desktop `4.66.1` / Engine `29.3.1`)
- **Data Modeling & Templating**: `pydantic>=2.0`, `jinja2>=3.1`
- **Verification Tooling**: `pytest==9.2.0`, `pytest-json-ctrf==0.6.5`, `flit_core==3.12.0`
- **Static Quality Tooling**: `ruff>=0.9`, `mypy>=1.14` (`strict = true`)

---

## Installation Instructions

### Prerequisites
- Python `3.12+`
- Git
- Docker Desktop (with Linux container engine running, e.g., `desktop-linux` context)
- `uv` (optional, used for fast Click baseline venv sync)

### 1. Create and Activate Virtual Environment

Windows (PowerShell):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e . --group dev
```

Linux / macOS:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e . --group dev
```

### 2. Verify Harbor and Docker

```bash
harbor --version
docker version
docker info
```

### 3. Prepare the Pinned Click Checkout (if reproducing from scratch)

If `repositories/click` is not yet cloned:

```bash
git clone https://github.com/pallets/click.git repositories/click
git -C repositories/click checkout 8.5.1
git -C repositories/click rev-parse HEAD
# Expected: cf19179e8e2fd54c601378cec9e0d21bb12b6fb1
```

Optional isolated host venv for Click test collection during Phase 2:
```bash
uv sync --project repositories/click --locked --python 3.14
```
(Update or copy to `workspace/venvs/click` if using default `FactoryPaths.from_root()` settings, or use the pre-configured `uv venv workspace/venvs/click`.)

---

## Configuration & Environment Variables

- **Target Repository Policy (`src/code_factory/config.py`)**: `TargetRepoPolicy` pins `repo_url = "https://github.com/pallets/click"`, `expected_tag = "8.5.1"`, and `base_commit = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"`.
- **Workspace Paths (`FactoryPaths.from_root()`)**: Resolves `repositories/click`, `workspace/venvs/click`, `workspace/pytest_cache`, `workspace/analysis`, `output/tasks`, `output/harbor_runs`, and `output/evidence` automatically relative to the project root.
- **LLM Provider Abstraction (`src/code_factory/ideation/llm_client.py`)**: No LLM vendor or API key is hard-coded.
  - By default (`LLMConfig(provider="disabled")`), `create_llm_client()` returns `DisabledLLMClient` and Phases 2–3 run offline deterministically using Layer C curated Click strategies (`ClickCuratedSpecStrategy`, `ClickCuratedPatchStrategy`, `ClickCuratedTestStrategy`) and `GenericPythonSpecStrategy`.
  - To enable an external LiteLLM-compatible model programmatically, construct `LLMConfig(provider="litellm", model="<provider/model>", api_key_env="<ENV_VAR_NAME>")`, set that env var at runtime, and pass `llm_client=create_llm_client(cfg)` into `TaskGenerationEngine` or `run_phase3_pipeline(...)`. Configured LLMs supply structured `StructuredSpecPayload`, `StructuredPatchPayload`, and `StructuredTestPayload` JSON validated against AST syntax, allowed paths, `git apply --check`, and black-box test independence — with honest `GenerationProvenance` (`llm` vs. `deterministic_fallback`).
- **Extensible Strategy Layer (`src/code_factory/strategies/`)**: Register custom `FeatureStrategy` / `SpecStrategy` / `PatchStrategy` / `TestStrategy` implementations via `StrategyRegistry` to add new feature archetypes or generators without altering `engine.py`. Only `pallets/click` ships with a verified `RepositoryAdapter` (`ClickRepositoryAdapter`) today; `zod` and `jsoncpp` adapters are not implemented.
- **Tracked Secret Hygiene**: No API keys, tokens, or `.env` files are stored or required in the repository.

---

## Running the Factory Pipeline

All pipeline stages are exposed as typed Python functions under `src/code_factory/` and can be executed end-to-end from the repository root using the `.venv` Python interpreter.

### Stage 1: Phase 2 — Deterministic Repository Analysis & Feature Discovery

Verifies repository integrity, indexes all 17 `src/click/*.py` modules via AST, collects Click pytest nodes, evaluates bug-fix/novelty gates, computes 5-task diversity combinations, and writes `workspace/analysis/*.json`:

```bash
python -c "from code_factory.phase2_runner import run_phase2_analysis; r = run_phase2_analysis(); print('Candidates:', len(r.evaluated_candidates), 'Viable:', r.diversity.viable_count, 'Recommended:', r.diversity.recommended_selection.selected_slugs if r.diversity.recommended_selection else None)"
```

### Stage 2: Phase 3 — Decoupled Synthesis & Docker Stage C Verification

Runs Phase 2 analysis, selects the 5 distinct shortlisted features, generates `instruction.md`, `solution.patch`, and isolated `feature_tests/`, builds `code-factory-click-stage-c:cf19179e8e2f` in Docker, and runs dual-execution verification (baseline vs. patched):

```bash
python -c "from code_factory.phase3_runner import run_phase3_pipeline; r = run_phase3_pipeline(); print('Stage C all_passed:', r.all_passed, 'Slugs:', r.selected_slugs)"
```

### Stage 3: Phase 4 — Generate Five Harbor `0.25.0` Task Packages

Assembles the five self-contained Harbor packages under `output/tasks/`, builds all 10 Docker images (agent + verifier per task), validates `TaskConfig` schema, verifies manifests/patches against clean `base_commit`, and executes `harbor lint`:

```bash
python -c "from code_factory.phase4_runner import run_phase4_packaging; r = run_phase4_packaging(build_docker=True); print('Phase 4 all_passed:', r.all_passed, 'Slugs:', r.task_slugs)"
```

### Stage 4: Phase 5 — Live Harbor `nop` and `oracle` Validations

Runs all ten sequential Harbor trials (`nop` and `oracle` for each of the 5 tasks), verifies strict reward and test breakdown contracts, re-verifies final package integrity, and writes `output/evidence/phase5_validation.json` and `output/evidence/PHASE5_VALIDATION_REPORT.md`:

```bash
python -c "from code_factory.phase5_runner import run_phase5_validation; r, jp, mp = run_phase5_validation(); print('Phase 5 all_passed:', r.all_passed, 'JSON:', jp, 'Report:', mp)"
```

*(Note: Pass `reuse_existing_passed=True` to `run_phase5_validation(reuse_existing_passed=True)` to rebuild evidence reports from already completed valid Harbor run directories under `output/harbor_runs/` without re-running all 10 containers.)*

---

## Standalone Harbor Commands (Single-Task Inspection & Replay)

### Lint Any Task Package
```bash
harbor lint output/tasks/command-aliases --json
```

### Run NOP Baseline (Expected Reward: `0.0`)
```bash
harbor run -p output/tasks/command-aliases -a nop -k 1 -o output/harbor_runs/manual-t1-nop --no-delete -y
```

### Run Oracle Reference Solution (Expected Reward: `1.0`)
```bash
harbor run -p output/tasks/command-aliases -a oracle -k 1 -o output/harbor_runs/manual-t1-oracle --no-delete -y
```

---

## Quality & Self-Test Checks

```bash
ruff check src tests
mypy src tests
pytest tests -o cache_dir=workspace/pytest_cache
```

---

## Expected Directory Structure

```text
code-factory/
├── pyproject.toml                       # Package & strict ruff/mypy/pytest configuration
├── docs/                                # Phase 0–2 planning & analysis documentation
├── src/code_factory/                    # Factory source code
│   ├── config.py                        # Pinned TargetRepoPolicy & FactoryPaths
│   ├── git_ops.py                       # Git integrity & clean-worktree enforcement
│   ├── engine.py                        # Layer A slug-free TaskGenerationEngine
│   ├── adapters/                        # Layer B RepositoryAdapter protocol & ClickAdapter
│   ├── analyzer/                        # AST symbol/import indexer & pytest collector
│   ├── ideation/                        # Discovery, bug-fix/novelty gates, diversity, LLM client
│   ├── strategies/                      # Layer C StrategyRegistry, validators, generic & Click strategies
│   ├── synthesis/                       # Strategy-routed spec/patch/test facades & Jinja2 templates
│   ├── packaging/                       # Harbor 0.25.0 package builder & validator
│   ├── validation/                      # Harbor CLI runner & Phase 5 evidence writers
│   └── phase{2,3,4,5}_runner.py         # End-to-end phase orchestrators
├── tests/                               # Factory unit & integration test suite
├── submission/                          # Judge documentation, technical report & demo script
│   ├── README.md
│   ├── TECHNICAL_REPORT.md
│   ├── VALIDATION_RESULTS.md
│   ├── DEMO_SCRIPT.md
│   └── SUBMISSION_CHECKLIST.md
└── output/
    ├── tasks/                           # 5 verified Harbor 0.25.0 feature tasks
    ├── evidence/                        # Machine- & human-readable validation reports
    └── harbor_runs/                     # Preserved Harbor trial artifacts & logs
```

---

## Troubleshooting

- **Windows `MAX_PATH` (`WinError 206` / `FileNotFoundError`) during `harbor run` on Windows hosts**:
  Harbor `0.25.0` extracts verifier workspace artifacts into `<output_dir>/<timestamp>/<trial>/.verifier-artifacts-*/1/workspace/...`. On Windows hosts without long-path support, long task slugs inside `-o` paths can exceed 260 characters (e.g., `examples/complex/complex/commands/cmd_status.py`). Use short `-o` output folder names such as `output/harbor_runs/t3-oracle` or `output/harbor_runs/t5-nop` (automated in `code_factory.phase5_runner`).
- **Docker daemon unavailable**:
  Ensure Docker Desktop is started and `docker context show` reports `desktop-linux` (Linux container backend). Verify with `docker run --rm hello-world`.
- **Modified `repositories/click` checkout**:
  `verify_repository_integrity()` intentionally aborts if `repositories/click` has uncommitted changes or is not checked out at `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Reset with `git -C repositories/click checkout --detach cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`.
- **Line endings on Windows**:
  Task package generation (`harbor_builder.py`) enforces `\n` (LF) endings on all generated files, shell scripts (`solve.sh`, `test.sh`), and patches so Linux Docker execution never fails on CRLF line endings.
