# Phase 0 — Validation Strategy (`pallets/click` + Harbor `0.25.*`)

## 1. Zero-Fabrication & Truthfulness Contract

No test results, rewards, or mutation scores are ever assumed or fabricated. Every validation verdict reported in Phase 5 must originate directly from real executions of `harbor`, `pytest`, `git`, and `docker` with raw outputs preserved under `output/harbor_runs/` and `output/evidence/`. **No validation runs have occurred during Phase 0.**

---

## 2. Five-Tier Verification Pipeline

| Tier | Command / Check | Mandatory Pass Criteria |
|---|---|---|
| **Tier 0: Click Baseline** | Clone `pallets/click` → verify 40-char `base_commit` → verify `git status --porcelain == ""` → Docker `pytest` | Unmodified tree; 100% of existing tests pass under `filterwarnings = ["error"]` |
| **Tier 1: Schema & Lint** | `TaskConfig.model_validate_toml`, `Task.is_valid_dir`, `harbor lint <task_dir> --json`, anti-leak scan | `0` schema errors; `harbor lint` exits `0` (`[]` findings); no `tests/` or `solution/` in agent image; no post-`base_commit` history |
| **Tier 2: Baseline (`nop`)** | `harbor run -p <task_dir> -a nop -k 1 -o <out_dir>/baseline --no-delete -y` | `verifier_result.rewards == {"reward": 0.0}`, `exception_info == null`, **100% `pass_to_pass` PASS**, **100% `fail_to_pass` FAIL** |
| **Tier 3: Oracle (`oracle`)** | `harbor run -p <task_dir> -a oracle -k 1 -o <out_dir>/oracle --no-delete -y` | `verifier_result.rewards == {"reward": 1.0}`, `exception_info == null`, **100% `fail_to_pass` PASS**, **100% `pass_to_pass` PASS** |
| **Tier 4: Mutation Testing** | Diff-scoped Python AST & hunk mutators on `solution.patch` | Valid-mutant kill rate `>= 85%` (target `>= 90%`) for all 5 tasks |

---

## 3. Exact `nop` & `oracle` Validation Commands and Workflow

For each generated task `<task_dir>` (`output/tasks/<task_slug>`), using the verified Harbor `0.25.x` CLI flags (`harbor/cli/jobs.py`):

### 3.1 Baseline (`nop`) Validation
```bash
harbor run -p <task_dir> -a nop -k 1 -o <out_dir>/baseline --no-delete -y
```
- **Execution**: `NopAgent` performs no operations; `/workspace` remains at unmodified `base_commit`. Harbor copies `/workspace` to the separate verifier container and executes `/tests/test.sh`.
- **Expected Results**:
  - Trial `result.json`: `exception_info == null`, `verifier_result.rewards == {"reward": 0.0}`.
  - `/logs/verifier/reward.txt`: `0`.
  - `/logs/verifier/test_breakdown.json`: `pass_to_pass_passed == pass_to_pass_total`, `fail_to_pass_passed == 0`, `fail_to_pass_failed == fail_to_pass_total` (clean feature/assertion failure, not a syntax error in test files).

### 3.2 Oracle (`oracle`) Validation
```bash
harbor run -p <task_dir> -a oracle -k 1 -o <out_dir>/oracle --no-delete -y
```
- **Execution**: `OracleAgent` uploads `solution/` to `/solution` and executes `/solution/solve.sh` (`git apply /solution/solution.patch`). Harbor transfers modified `/workspace` into the separate verifier container and executes `/tests/test.sh`.
- **Expected Results**:
  - Trial `result.json`: `exception_info == null`, `verifier_result.rewards == {"reward": 1.0}`, no `agent/exit-code.txt`.
  - `/logs/verifier/reward.txt`: `1`.
  - `/logs/verifier/test_breakdown.json`: `fail_to_pass_passed == fail_to_pass_total` AND `pass_to_pass_passed == pass_to_pass_total` (zero skips, zero missing IDs).

### 3.3 Grader Contract (`/tests/test.sh` + `/tests/grade.py`)
- Disables `set -e` around `pytest` invocations so a baseline failure never aborts before writing `/logs/verifier/reward.txt` (avoiding Harbor's `RewardFileNotFoundError`).
- Verifies `/workspace/tests/` checksums against `/tests/upstream_checksums.json` to prevent tampering with regression tests.
- Runs `pass_to_pass` (`--ctrf /logs/verifier/ctrf_p2p.json`) and `/tests/feature_tests` (`--ctrf /logs/verifier/ctrf_f2p.json`) separately, confirming every listed node ID in `/tests/pass_to_pass.json` and `/tests/fail_to_pass.json` executed and passed.
- Writes scalar `1` or `0` to `/logs/verifier/reward.txt` and diagnostics to `/logs/verifier/test_breakdown.json` (avoiding `VerifierOutputParseError` from nested fields in `reward.json`).

---

## 4. Diff-Scoped Python AST Mutation Testing (`mutation_engine.py`)

To prove `fail_to_pass` tests catch incorrect or incomplete implementations:
1. **Scope**: Mutates only Python AST nodes touching added/modified lines in `solution.patch` (excluding docstrings, comments, and `if t.TYPE_CHECKING:` blocks).
2. **Operators**:
   - Comparison/membership inversions (`<` ↔ `<=`, `>` ↔ `>=`, `==` ↔ `!=`, `is` ↔ `is not`, `in` ↔ `not in`)
   - Logical/boolean flips (`and` ↔ `or`, `True` ↔ `False`, unary `not` toggle)
   - Arithmetic/constant perturbations (`+` ↔ `-`, `0` ↔ `1`, `n` ↔ `n ± 1`, altered kwarg defaults)
   - Control-flow/guard removals (force `if` condition `True`/`False`, drop `raise UsageError`/`BadParameter`/`ValueError`, stub return `None`/`""`/`[]`)
   - Partial-patch hunk deletion (drop individual feature hunks)
3. **Accounting**:
   - `python -m py_compile` failures are classified `STILLBORN` (excluded from denominator).
   - Any mutant failing or timing out on `fail_to_pass` is `KILLED`; passing all `fail_to_pass` tests is `SURVIVED`.
   - **Score**: `KILLED / (KILLED + SURVIVED) >= 0.85` (target `>= 0.90`). Survivors trigger targeted black-box test augmentation and full re-validation.

---

## 5. Reproducible Evidence Bundle (`output/evidence/`)

```text
output/evidence/
├── summary.json                    # Cross-task pass/fail matrix across all 5 tasks
└── <task_slug>/
    ├── metadata.json               # Repo URL, shared 40-char base_commit, task SHA-256, diversity axes
    ├── lint_report.json            # Raw `harbor lint <task_dir> --json` output
    ├── baseline_nop_result.json    # Parsed Harbor TrialResult + test_breakdown.json for nop (0.0)
    ├── oracle_result.json          # Parsed Harbor TrialResult + test_breakdown.json for oracle (1.0)
    ├── mutation_report.json        # Mutant diffs, KILLED/SURVIVED/STILLBORN counts, score
    └── replay.sh                   # Exact commands to replay lint, nop, and oracle locally
```
