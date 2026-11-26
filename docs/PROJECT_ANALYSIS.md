# Phase 0 — Project Analysis: Innodata AI Hackathon Track 1 (Coding Task Factory)

## 1. Objective & Non-Negotiable Constraints

We are designing a production-grade **Coding Task Factory** in **Python** for **Innodata AI Hackathon — Track 1**. Given the selected approved repository **`https://github.com/pallets/click`**, the pipeline must automatically analyze the codebase at **one** real, stable, unmodified starting commit (`base_commit`) and generate **exact five (`5`)** distinct, realistic, Harbor-compatible (`harbor==0.25.*`) **feature-development** task packages.

### Core Rules
- **Single Approved Repository**: `https://github.com/pallets/click` (selected; **not cloned or modified during Phase 0**).
- **Feature Development Only**: Bug-fix, crash-fix, typo-fix, or regression-fix tasks are strictly prohibited. Every task must introduce a realistic, net-new capability not already present in the selected upstream commit.
- **Shared Clean Starting Commit**: All five generated tasks must use the **same** verified, unmodified **full 40-character Git SHA** (`base_commit`) recorded in every task's `task.toml`, where the original repository builds and **100% of existing tests pass**.
- **Harbor `0.25.*` Compliance**: Packages must strictly follow the official `harbor==0.25.*` interface without inventing unsupported `task.toml` configuration fields or unverified commands.
- **Empirical Verification (Zero Fabrication)**: Every task must pass Harbor `nop` (`reward == 0.0`), Harbor `oracle` (`reward == 1.0`), `harbor lint`, and diff-scoped mutation testing in Phase 5. **No tests have been executed yet in Phase 0.**

---

## 2. Target Repository Analysis: `pallets/click`

Read-only inspection of `https://github.com/pallets/click` (via GitHub metadata, `pyproject.toml`, `CHANGES.md`, and selected test files — without cloning) establishes key engineering properties that govern analyzer, synthesis, and Harbor container design:

### 2.1 Repository Profile & Toolchain (Observed Read-Only)
- **Default Branch**: `main` (observed HEAD: `08b803cf32ceb2ae6a772c62d5da42757a897d44`, `pyproject.toml` `version = "8.6.0.dev"`).
- **Latest Release Tags**: `8.5.1` (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`, released 2026-11-09), `8.5.0` (`8b19813f2bfca99f1018a587a8cf54fc959f2e5d`).
- **Python & Build System**: `requires-python = ">=3.11"`; build backend `flit_core>=3.11,<4` using a `src/click/` layout and **zero third-party runtime dependencies** (stdlib-only).
- **Testing & Quality Configuration (`pyproject.toml`)**:
  - `testpaths = ["tests"]` with `pytest` as the sole dependency in `[dependency-groups].tests`.
  - **`filterwarnings = ["error"]`**: Every Python warning becomes a test failure. Generated features and tests must emit zero unintended warnings.
  - **`addopts = "-m 'not stress'"`**: High-iteration `@pytest.mark.stress` tests are deselected by default; `pass_to_pass` enumeration must match default `pytest` selection so counts stay exact.
  - Upstream static checks: `mypy` (`strict = true`), `pyright` (`basic`), `ruff` (`B, E, F, I, UP, W, ICN` with `typing = "t"` and single-line sorted imports).

### 2.2 Module Architecture (`src/click/` — 18 Modules)
| Subsystem | Modules | Key Abstractions / Responsibilities |
|---|---|---|
| **Core Command Model** | `core.py`, `decorators.py`, `globals.py` | `Command`, `Group`, `Context`, `Parameter`, `Option`, `Argument`, callbacks, decorators (`@command`, `@group`, `@option`, `@argument`, `version_option`, `custom_version_option`, etc.) |
| **Parsing & Types** | `parser.py`, `types.py` | `_OptionParser`, flag/prefix/splitting mechanics; `ParamType` subclasses (`Choice`, `IntRange`, `FloatRange`, `DateTime`, `File`, `Path`, `Tuple`, `UUIDParameterType`) |
| **Formatting & Errors** | `formatting.py`, `exceptions.py`, `_textwrap.py` | `HelpFormatter`, `HelpRecord`, `wrap_text`, `join_options`; `ClickException`, `UsageError`, `BadParameter`, `MissingParameter`, `NoSuchOption`, `FileError`, `Exit`, `Abort` |
| **Terminal UI & Utils** | `termui.py`, `_termui_impl.py`, `utils.py`, `_compat.py`, `_utils.py`, `_winconsole.py` | `prompt`, `confirm`, `progressbar`, `edit`, `echo_via_pager`, `style`/`unstyle`/`secho`, `echo`, `LazyFile`, `KeepOpenFile`, `open_file`, `get_app_dir` |
| **Shell Completion & Testing** | `shell_completion.py`, `testing.py` | `ShellComplete`, `BashComplete`, `ZshComplete`, `FishComplete`, `PowerShellComplete`, `CompletionItem`; `CliRunner`, `Result`, `isolated_filesystem` |

### 2.3 Critical Upstream Test Invariants (`tests/`)
1. **`tests/test_imports.py` (`test_light_imports`)**: Hooks `builtins.__import__` during `import click` and asserts every top-level stdlib import belongs to an explicit `ALLOWED_IMPORTS` set (`json`, `pathlib`, `dataclasses`, `difflib`, `subprocess`, etc. are **not** in `ALLOWED_IMPORTS`). Features requiring non-allowlisted stdlib modules **must import them lazily inside functions/methods**.
2. **`tests/test_info_dict.py`**: Asserts exact `to_info_dict()` dictionaries for `Command`, `Group`, `Option`, `Argument`, and `ParamType`. New parameters or attributes must preserve existing default `to_info_dict()` schemas so `pass_to_pass` tests remain green.

---

## 3. Local Environment Audit (Observed Baseline)

| Component | Observed Status | Verification Status in Phase 0 |
|---|---|---|
| **Workspace** | `C:\Users\Polak\Downloads\Projects\code-factory` with pre-existing `.venv/` (`pip 26.3` only) and `docs/` | Verified via directory & `pip list` inspection |
| **Host OS** | Windows (`win32`) | Verified |
| **Python** | `3.12.10` (plus `3.9`, `3.14`) | Verified (`>=3.12` meets Harbor `0.25.0` and Click `>=3.11`) |
| **Git & uv** | `git.exe` and `uv.exe` installed | Verified on PATH |
| **Docker** | CLI `29.3.1` (`desktop-linux` context); **daemon currently stopped** (`docker info` empty) | **Not yet verified running** (must start Docker Desktop in Phase 1) |
| **Harbor** | **Not yet installed** in `.venv/`, system Python, or WSL | Schema verified directly from PyPI `harbor-0.25.0-py3-none-any.whl` and `0.25.1.dev` diff; **local CLI execution not yet verified** |
| **Click Baseline Tests** | Not cloned or run yet (per Phase 0 restrictions) | **Not yet verified** (will run in Phase 1 inside Docker) |

---

## 4. Official Harbor `0.25.*` Task Interface Analysis

All Harbor `0.25.x` details below were **verified directly from the official PyPI wheel `harbor-0.25.0-py3-none-any.whl`** (`Requires-Python: >=3.12`), cross-checked against `0.25.1.dev202611130623` (`TaskConfig` schema unchanged; `0.25.1.dev` added `.harborignore` lint rules) and Harbor documentation summaries.

### 4.1 Task Directory Layout (`harbor/models/task/paths.py`, `harbor/models/task/task.py`)
```text
<task_id>/
├── instruction.md              # Required agent prompt (leading canary comments stripped)
├── task.toml                   # Required TaskConfig (schema_version = "1.4")
├── environment/                # Required unless [environment].docker_image is set
│   └── Dockerfile              # Agent container image (WORKDIR /workspace)
├── solution/                   # Uploaded ONLY by OracleAgent to /solution
│   ├── solve.sh                # Reference execution script (Linux .sh)
│   └── solution.patch          # Reference patch applied by solve.sh
└── tests/                      # Copied into /tests (or baked via tests/Dockerfile)
    ├── Dockerfile              # Separate verifier image (must COPY . /tests/)
    ├── test.sh                 # Verifier entrypoint; writes /logs/verifier/reward.txt
    ├── grade.py                # Deterministic grader verifying CTRF vs JSON manifests
    ├── fail_to_pass.json       # Independent feature test node IDs
    ├── pass_to_pass.json       # Baseline regression test node IDs
    └── feature_tests/          # Independent black-box pytest file(s)
```
> Note: Harbor's `TaskFileFilter` reads `.harborignore` only inside `tests/` and `solution/` (not task root), and `harbor 0.25.1.dev` emits `unused-harborignore` if placed elsewhere. We will avoid root `.harborignore` files.

### 4.2 Exact `task.toml` Schema (`harbor/models/task/config.py`, `harbor/lint/task.py`)
`harbor lint` parses `task.toml` and runs `_unknown_fields(raw, TaskConfig)`, rejecting **any unrecognized top-level or section field** (`LintRule.UNKNOWN_CONFIG_FIELD`):
- **Top-level**: `schema_version = "1.4"` (migrates legacy `"version"`), optional `source`, optional `multi_step_reward_strategy` (omit for single-step), `artifacts` (`list[str | ArtifactConfig]`).
- **`[task]`** (`PackageInfo`): `name` (`org/name` matching `^[a-zA-Z0-9][a-zA-Z0-9._-]*/[a-zA-Z0-9][a-zA-Z0-9._-]*$` without `..`), `version`, `description`, `authors` (`[{ name, email? }]`), `keywords`.
- **`[metadata]`** (`dict[str, Any]`): Open dictionary permitted by `_unknown_fields`. Standard Harbor metadata includes `difficulty` (`easy|medium|hard`), `category`, `tags`. **Recording `base_commit = "<40-char-sha>"` inside `[metadata]` in `task.toml` satisfies the hackathon requirement without inventing disallowed `TaskConfig` fields.**
- **`[verifier]`**: `timeout_sec` (`float`, default `600.0`), `environment_mode` (`"shared"` | `"separate"` | `None`; defaults to `"shared"` if omitted, **but `harbor lint` fails with `shared-verifier` unless set to `"separate"`**), `user`, `env`, `network_mode`, `allowed_hosts`, optional `[verifier.environment]`, `[[verifier.collect]]`.
- **`[agent]`**: `timeout_sec`, `user`, `network_mode`, `allowed_hosts`.
- **`[environment]`**: `build_timeout_sec` (`600.0`), `docker_image`, `os` (`"linux"` default), `cpus`, `memory_mb`, `storage_mb`, `gpus`, `workdir`, `env`, `healthcheck`, `network_mode` (`"public"` default), `allowed_hosts`. (Deprecated: `memory`, `storage`, `allow_internet`).
- **`[solution]`**: `env`.

### 4.3 `nop`, `oracle`, `separate` Mode & Reward Workflow (`trial/single_step.py`, `agents/{nop,oracle}.py`, `verifier/verifier.py`)
1. **Container Setup**: Harbor builds `environment/Dockerfile` and mounts `/logs/agent`, `/logs/verifier`, `/logs/artifacts`.
2. **Agent Execution**:
   - **`nop`** (`NopAgent`): Does nothing (`setup` and `run` are `pass`), leaving `/workspace` unmodified at `base_commit`.
   - **`oracle`** (`OracleAgent`): Uploads `solution/` to `/solution`, runs `chmod +x /solution/solve.sh` as `root`, executes `/solution/solve.sh` (logging stdout to `/logs/agent/oracle.txt`), and writes `exit-code.txt` on non-zero exit.
3. **Artifact Transfer in `separate` Mode (`trial/artifact_handler.py`, `environments/tar_transfer.py`)**:
   - Harbor downloads ONLY `artifacts` declared in `task.toml` (plus `/logs/artifacts`), stops the agent container, starts a fresh verifier container from `tests/Dockerfile`, and restores artifacts to their original `source` paths via `copy_via_tar(..., filter="data")` (which **drops symlinks pointing outside the artifact root** and calls `empty_dirs()` on target).
   - **Design Consequence for Click**: Install Python toolchain (`/opt/venv` with `flit_core`) **outside** `/workspace`, and configure `artifacts = [{ source = "/workspace", exclude = [".git", "__pycache__", ".pytest_cache"] }]` so agent modifications transfer cleanly without symlink loss.
   - **`bundled_tests = True` Nuance (`models/task/verifier_mode.py`)**: Because `tests/Dockerfile` exists, Harbor sets `skip_tests_upload = True` during `Verifier.verify()`. Therefore `tests/Dockerfile` **must** run `COPY . /tests/` and bake `pytest` + `pytest-json-ctrf` at image build time (also required by `LintRule.VERIFIER_RUNTIME_INSTALL`).
4. **Reward Contract (`verifier/verifier.py`)**:
   - Harbor removes stale `/logs/verifier/reward.{txt,json}`, runs `/tests/test.sh` (normalizing CRLF to LF on Windows uploads if uploaded), then parses `/logs/verifier/reward.json` (flat `dict[str, int|float]` or single finite number; nested dicts/strings raise `VerifierOutputParseError`) OR `/logs/verifier/reward.txt` (single finite float → `{"reward": value}`).
   - Missing reward files raise `RewardFileNotFoundError` (trial exception rather than `0.0`), so `tests/test.sh` must always write `1` or `0` to `/logs/verifier/reward.txt`.

### 4.4 Harbor `0.25.0` CLI Commands (Verified in `harbor/cli/`)
- `harbor run -p <task_dir> -a nop -k 1 -o <out_dir> --no-delete -y`
- `harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y`
- `harbor lint <task_dir> [--json]` (deterministic static task & compose linter; exit `0` iff 0 findings)
- `harbor check <task_dir>` (LLM rubric quality check; `harbor task check` was removed in 0.25.0)
- `harbor task schema` (dumps `TaskConfig.model_json_schema()`)

---

## 5. Explicitly Marked Uncertainties & Verification Gaps

| Area | What Is Verified in Phase 0 | What Cannot Be Verified Until Phase 1 / Clarification |
|---|---|---|
| **Local Harbor Execution** | `harbor==0.25.0` source code & CLI signatures from PyPI wheel | Actual runtime execution of `harbor --version`, `harbor lint`, and `harbor run` on this Windows host (Harbor not installed yet; Docker Desktop daemon is currently stopped). |
| **External Grader Layout for `base_commit` / JSON Manifests** | `[metadata].base_commit` in `task.toml` and `tests/{fail_to_pass,pass_to_pass}.json` pass `harbor lint` and work inside `/tests/` | Whether an external hackathon evaluation script inspects `tests/{fail_to_pass,pass_to_pass}.json` and `[metadata].base_commit` only, or also expects copies at `<task_dir>/` root. |
| **Click Starting Commit (`8.5.1` vs `main`)** | Tag `8.5.1` (`cf19179e...`) and `main` HEAD (`08b803cf...`) exist on GitHub | Whether `8.5.1` or `main` passes 100% of `pytest` / `mypy` / `ruff` in Docker locally (prohibited from cloning/running tests in Phase 0). |
| **`pytest-json-ctrf` Under Click `filterwarnings = ["error"]`** | Click `pyproject.toml` sets `filterwarnings = ["error"]` | Whether `pytest-json-ctrf==0.3.5` emits any runtime Python warning under `pytest 8.4.1` + Python `3.12` when `pyproject.toml` is active. |
| **`[agent].user` Policy** | `harbor lint` default rules allow omitted/`root`; `--select ALL` flags `root-agent` | Whether tasks should run agents as `root` (Harbor template default) or as a dedicated non-root `agent` user owning `/workspace`. |
| **LLM Provider Configuration** | Pipeline requires an AI model for Phase 2–3 ideation, patch, and test generation | Which provider/API key (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, etc.) is configured in `.env`. |
