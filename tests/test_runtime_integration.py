"""Genuine subprocess runtime integration tests for unseen-feature synthesis and execution."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from code_factory.adapters.base import read_git_blob
from code_factory.analyzer.models import (
    FunctionSymbol,
    ModuleAnalysis,
    ParameterSpec,
    PyprojectSummary,
    RepoProfile,
    TestInventory,
    UpstreamInvariants,
)
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.engine import TaskGenerationEngine, _private_symbols_added_by_patch
from code_factory.git_ops import RepoIntegrityReport, get_working_tree_status
from code_factory.ideation.llm_client import (
    DisabledLLMClient,
    GenerationProvenance,
    LLMClient,
)
from code_factory.ideation.models import FeatureCandidate, NoveltyProbe
from code_factory.strategies.base import StrategyNotFoundError, StrategyRegistry
from code_factory.strategies.defaults import build_generic_strategy_registry
from code_factory.strategies.generic_specs import GenericPythonSpecStrategy
from code_factory.strategies.patch_validator import (
    build_unified_diff_for_updates,
    validate_patch_candidate,
)
from code_factory.strategies.test_validator import (
    select_pass_to_pass_ids,
    validate_feature_tests_candidate,
)
from code_factory.synthesis.models import (
    FeatureTestBundle,
    PytestRunSummary,
    ReferencePatch,
    StageCValidationReport,
    TaskSpecification,
)

_COUNT_PATTERNS: dict[str, re.Pattern[str]] = {
    "passed": re.compile(r"(\d+)\s+passed\b"),
    "failed": re.compile(r"(\d+)\s+failed\b"),
    "skipped": re.compile(r"(\d+)\s+skipped\b"),
    "errored": re.compile(r"(\d+)\s+errors?\b"),
}


def _git(cwd: Path, args: list[str]) -> str:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return res.stdout.strip()


def _parse_pytest_counts(output: str) -> dict[str, int]:
    counts = {key: 0 for key in _COUNT_PATTERNS}
    summary_line = next(
        (
            line.strip()
            for line in reversed(output.splitlines())
            if line.strip().startswith("=")
            and any(tok in line for tok in ("passed", "failed", "error"))
        ),
        output,
    )
    for key, pattern in _COUNT_PATTERNS.items():
        match = pattern.search(summary_line)
        if match is not None:
            counts[key] = int(match.group(1))
    return counts


def _sandbox_env(src_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(src_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run_real_pytest(
    work_dir: Path, targets: list[str], *, cache_dir: Path, basetemp: Path
) -> PytestRunSummary:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-o",
        f"cache_dir={cache_dir}",
        f"--basetemp={basetemp}",
        "-rA",
        *targets,
    ]
    start = time.monotonic()
    res = subprocess.run(
        cmd,
        cwd=work_dir,
        env=_sandbox_env(work_dir / "src"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    elapsed = round(time.monotonic() - start, 3)
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    counts = _parse_pytest_counts(combined)
    tail = "\n".join(combined.strip().splitlines()[-40:])
    return PytestRunSummary(
        command=" ".join(cmd[1:]),
        exit_code=res.returncode,
        passed=counts["passed"],
        failed=counts["failed"],
        skipped=counts["skipped"],
        errored=counts["errored"],
        duration_sec=elapsed,
        stdout_tail=tail,
    )


def _collect_real_pytest_nodes(
    work_dir: Path, targets: list[str], *, cache_dir: Path
) -> list[str]:
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "addopts=",
            "-o",
            f"cache_dir={cache_dir}",
            "--collect-only",
            "-q",
            *targets,
        ],
        cwd=work_dir,
        env=_sandbox_env(work_dir / "src"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return [
        ln.strip()
        for ln in res.stdout.splitlines()
        if "::" in ln and ln.strip().startswith("tests/")
    ]


def _init_greeter_git_repo(tmp_path: Path) -> tuple[Path, str]:
    """Create a real standalone Git Python project with passing baseline tests."""
    repo = tmp_path / "greeter_repo"
    (repo / "src" / "greeter").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    (repo / ".gitignore").write_text(
        "__pycache__/\n*.py[cod]\n.pytest_cache/\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["flit_core>=3.11,<4"]\n'
        'build-backend = "flit_core.buildapi"\n\n'
        '[project]\nname = "greeter"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n\n'
        '[tool.pytest.ini_options]\npythonpath = ["src"]\ntestpaths = ["tests"]\n'
        'addopts = "-v"\n',
        encoding="utf-8",
        newline="\n",
    )
    (repo / "src" / "greeter" / "__init__.py").write_text(
        '"""Simple greeter package."""\n\n\n'
        "def format_greeting(name: str) -> str:\n"
        '    """Return a standard greeting for name."""\n'
        "    if not name.strip():\n"
        '        raise ValueError("name must be non-empty")\n'
        '    return f"Hello, {name}!"\n',
        encoding="utf-8",
        newline="\n",
    )
    (repo / "tests" / "test_greeter.py").write_text(
        "import pytest\n\n"
        "from greeter import format_greeting\n\n\n"
        "def test_basic_greeting() -> None:\n"
        '    assert format_greeting("World") == "Hello, World!"\n\n\n'
        "def test_blank_name_rejected() -> None:\n"
        "    with pytest.raises(ValueError):\n"
        '        format_greeting("   ")\n',
        encoding="utf-8",
        newline="\n",
    )

    _git(repo, ["init", "-q"])
    _git(repo, ["config", "core.autocrlf", "false"])
    _git(repo, ["config", "user.name", "Runtime Auditor"])
    _git(repo, ["config", "user.email", "audit@example.invalid"])
    _git(repo, ["add", "."])
    _git(repo, ["commit", "-q", "-m", "baseline implementation"])
    return repo, _git(repo, ["rev-parse", "HEAD"])


def _analyze_greeter_repo(repo_dir: Path, base_sha: str, cache_dir: Path) -> RepoProfile:
    """Build RepoProfile from actual AST parsing and real subprocess pytest collection."""
    init_rel = "src/greeter/__init__.py"
    source = (repo_dir / init_rel).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=init_rel)
    funcs = [
        FunctionSymbol(
            name=node.name,
            qualname=node.name,
            line=node.lineno,
            end_line=node.end_lineno or node.lineno,
            parameters=[
                ParameterSpec(name=arg.arg, kind="positional_or_keyword")
                for arg in node.args.args
            ],
            return_annotation=ast.unparse(node.returns) if node.returns else None,
        )
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    ]
    selected_nodes = _collect_real_pytest_nodes(
        repo_dir, ["tests/test_greeter.py"], cache_dir=cache_dir
    )
    mod = ModuleAnalysis(
        module_name="greeter.__init__",
        relative_path=init_rel,
        subsystem="formatting",
        line_count=len(source.splitlines()),
        functions=funcs,
        public_symbols=[f.name for f in funcs],
    )
    return RepoProfile(
        repo_url="https://example.invalid/greeter",
        integrity=RepoIntegrityReport(
            repo_path=str(repo_dir),
            origin_url="https://example.invalid/greeter",
            head_commit=base_sha,
            checked_out_tags=["0.1.0"],
            is_clean=True,
            dirty_entries=[],
            verified_at_utc="2026-11-26T00:00:00+00:00",
        ),
        pyproject=PyprojectSummary(
            name="greeter",
            version="0.1.0",
            requires_python=">=3.12",
            build_backend="flit_core.buildapi",
        ),
        modules=[mod],
        invariants=UpstreamInvariants(),
        tests=TestInventory(
            total_files=1,
            pytest_files=1,
            typing_files=0,
            collected_total=len(selected_nodes),
            selected_default_count=len(selected_nodes),
            deselected_default_count=0,
            selected_node_ids=selected_nodes,
            collection_command="pytest --collect-only -q tests/test_greeter.py",
            test_files_by_subsystem={"formatting": ["tests/test_greeter.py"]},
        ),
    )


def _unseen_salutation_feature() -> FeatureCandidate:
    return FeatureCandidate(
        slug="custom-salutation-prefix",
        title="Configurable salutation prefix in format_greeting",
        subsystem="formatting",
        archetype="string_formatting_extension",
        api_surface_pattern="optional_keyword_parameter",
        difficulty="medium",
        summary="Extend format_greeting with an optional keyword-only salutation parameter.",
        rationale="Allows callers to customize greeting prefixes without duplicate wrappers.",
        target_files=["src/greeter/__init__.py"],
        target_symbols=["greeter.__init__.format_greeting"],
        new_public_api=["format_greeting(name: str, *, salutation: str = 'Hello') -> str"],
        acceptance_criteria=[
            "Calling format_greeting('Ada') preserves existing 'Hello, Ada!' output.",
            "Calling format_greeting('Ada', salutation='Hi') returns 'Hi, Ada!'.",
            "Empty or whitespace-only salutation raises ValueError.",
            "Single-character salutation values and non-empty names format cleanly.",
        ],
        probe=NoveltyProbe(
            parameter_checks=[("greeter.__init__", "format_greeting", "salutation")],
            source_terms=["salutation"],
        ),
        detector_evidence="format_greeting accepts only (name: str).",
    )


class _DeterministicSalutationPatchStrategy:
    """Layer C PatchStrategy synthesizing and validating a patch against base_commit."""

    strategy_id = "greeter_salutation_patch"

    def supports_patch(self, spec: TaskSpecification) -> bool:
        return spec.api_surface_pattern == "optional_keyword_parameter" and bool(
            spec.relevant_modules
        )

    def synthesize_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> ReferencePatch:
        del llm_client, allow_fallback
        rel = spec.relevant_modules[0]
        orig = read_git_blob(repo_dir, spec.base_commit, rel)
        updated = (
            '"""Simple greeter package."""\n\n\n'
            "def _validate_salutation(salutation: str) -> str:\n"
            "    if not salutation.strip():\n"
            '        raise ValueError("salutation must be non-empty")\n'
            "    return salutation\n\n\n"
            'def format_greeting(name: str, *, salutation: str = "Hello") -> str:\n'
            '    """Return a greeting for name using an optional salutation prefix."""\n'
            "    if not name.strip():\n"
            '        raise ValueError("name must be non-empty")\n'
            "    prefix = _validate_salutation(salutation)\n"
            '    return f"{prefix}, {name}!"\n'
        )
        patch_text = build_unified_diff_for_updates(
            {rel: orig}, {rel: updated}, ordered_files=[rel]
        )
        ok, errors = validate_patch_candidate(
            repo_dir=repo_dir,
            base_commit=spec.base_commit,
            allowed_modules=spec.relevant_modules,
            patch_text=patch_text,
            declared_modified_files=[rel],
        )
        if not ok:
            raise RuntimeError("; ".join(errors))
        return ReferencePatch(
            slug=spec.slug,
            base_commit=spec.base_commit,
            modified_files=[rel],
            patch_text=patch_text,
            apply_check_passed=True,
            generator_mode=f"deterministic:{self.strategy_id}",
            provenance=GenerationProvenance(
                stage="patch",
                strategy_id=self.strategy_id,
                mode="deterministic",
            ),
        )


class _DeterministicSalutationTestStrategy:
    """Patch-blind Layer C TestStrategy relying solely on spec public API contracts."""

    strategy_id = "greeter_salutation_tests"

    def supports_tests(self, spec: TaskSpecification, profile: RepoProfile) -> bool:
        del profile
        return spec.api_surface_pattern == "optional_keyword_parameter" and bool(
            spec.acceptance_criteria
        )

    def synthesize_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> FeatureTestBundle:
        del mandatory_regression_files, llm_client, allow_fallback
        fname = "test_feature_salutation_prefix.py"
        src = (
            "import pytest\n\n"
            "from greeter import format_greeting\n\n\n"
            "def test_custom_salutation_formatting() -> None:\n"
            '    assert format_greeting("Ada") == "Hello, Ada!"\n'
            '    assert format_greeting("Ada", salutation="Hi") == "Hi, Ada!"\n'
            '    assert format_greeting("Ada", salutation="Q") == "Q, Ada!"\n\n\n'
            "def test_empty_and_whitespace_salutation_raise_value_error() -> None:\n"
            "    with pytest.raises(ValueError):\n"
            '        format_greeting("Ada", salutation="")\n'
            "    with pytest.raises(ValueError):\n"
            '        format_greeting("Ada", salutation="   \\t")\n\n\n'
            "def test_preserves_name_validation_with_custom_salutation() -> None:\n"
            "    with pytest.raises(ValueError):\n"
            '        format_greeting("   ", salutation="Welcome")\n'
            '    assert format_greeting("Lin", salutation="Welcome") == "Welcome, Lin!"\n'
        )
        valid, f2p_ids, errors = validate_feature_tests_candidate(
            test_filename=fname,
            test_source=src,
            spec=spec,
        )
        if not valid:
            raise ValueError("; ".join(errors))
        p2p_ids = select_pass_to_pass_ids(profile, spec.relevant_regression_tests)
        return FeatureTestBundle(
            slug=spec.slug,
            test_filename=fname,
            test_source=src,
            fail_to_pass_ids=f2p_ids,
            relevant_pass_to_pass_files=list(spec.relevant_regression_tests),
            pass_to_pass_ids=p2p_ids,
            generator_mode=f"deterministic:{self.strategy_id}",
            provenance=GenerationProvenance(
                stage="tests",
                strategy_id=self.strategy_id,
                mode="deterministic",
            ),
        )


class _RealSubprocessRepoAdapter:
    """Real non-mocked RepositoryAdapter executing pytest via subprocess before/after patch."""

    adapter_id = "greeter-subprocess-adapter"

    def __init__(
        self,
        profile: RepoProfile,
        candidates: list[FeatureCandidate],
        sandbox_root: Path,
    ) -> None:
        self._profile = profile
        self._candidates = candidates
        self._sandbox_root = sandbox_root
        self.full_suite_summary: PytestRunSummary | None = None

    def analyze_repository(
        self, paths: FactoryPaths, policy: TargetRepoPolicy, *, collect_nodes: bool = True
    ) -> RepoProfile:
        del paths, policy, collect_nodes
        return self._profile

    def discover_candidates(self, profile: RepoProfile, repo_dir: Path) -> list[FeatureCandidate]:
        del profile, repo_dir
        return list(self._candidates)

    def mandatory_regression_files(self) -> tuple[str, ...]:
        return ("tests/test_greeter.py",)

    def _clone_clean_copy(self, source_repo: Path, base_commit: str, label: str) -> Path:
        dest = self._sandbox_root / label
        subprocess.run(
            ["git", "clone", "--quiet", str(source_repo), str(dest)],
            check=True,
            capture_output=True,
        )
        _git(dest, ["checkout", "--quiet", base_commit])
        return dest

    def _run_unpatched_checks(
        self,
        spec: TaskSpecification,
        tests_bundle: FeatureTestBundle,
        repo_dir: Path,
        cache_dir: Path,
    ) -> tuple[list[str], list[str], PytestRunSummary, PytestRunSummary]:
        f2p_rel = f"tests/{tests_bundle.test_filename}"
        p2p_files = list(tests_bundle.relevant_pass_to_pass_files)
        baseline_repo = self._clone_clean_copy(repo_dir, spec.base_commit, "baseline_sandbox")
        (baseline_repo / f2p_rel).write_text(
            tests_bundle.test_source, encoding="utf-8", newline="\n"
        )
        f2p_nodes = _collect_real_pytest_nodes(baseline_repo, [f2p_rel], cache_dir=cache_dir)
        p2p_nodes = _collect_real_pytest_nodes(baseline_repo, p2p_files, cache_dir=cache_dir)
        p2p_sum = _run_real_pytest(
            baseline_repo,
            p2p_files,
            cache_dir=cache_dir,
            basetemp=self._sandbox_root / "tmp_b_p2p",
        )
        f2p_sum = _run_real_pytest(
            baseline_repo,
            [f2p_rel],
            cache_dir=cache_dir,
            basetemp=self._sandbox_root / "tmp_b_f2p",
        )
        return f2p_nodes, p2p_nodes, p2p_sum, f2p_sum

    def _run_patched_checks(
        self,
        spec: TaskSpecification,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        repo_dir: Path,
        cache_dir: Path,
        *,
        verify_full_suite: bool,
    ) -> tuple[PytestRunSummary, PytestRunSummary]:
        f2p_rel = f"tests/{tests_bundle.test_filename}"
        p2p_files = list(tests_bundle.relevant_pass_to_pass_files)
        patched_repo = self._clone_clean_copy(repo_dir, spec.base_commit, "patched_sandbox")
        patch_file = self._sandbox_root / "candidate.patch"
        patch_file.write_text(patch.patch_text, encoding="utf-8", newline="\n")
        subprocess.run(
            ["git", "-C", str(patched_repo), "apply", "--check", str(patch_file)], check=True
        )
        subprocess.run(["git", "-C", str(patched_repo), "apply", str(patch_file)], check=True)
        (patched_repo / f2p_rel).write_text(
            tests_bundle.test_source, encoding="utf-8", newline="\n"
        )
        p2p_sum = _run_real_pytest(
            patched_repo,
            p2p_files,
            cache_dir=cache_dir,
            basetemp=self._sandbox_root / "tmp_p_p2p",
        )
        f2p_sum = _run_real_pytest(
            patched_repo,
            [f2p_rel],
            cache_dir=cache_dir,
            basetemp=self._sandbox_root / "tmp_p_f2p",
        )
        if verify_full_suite:
            self.full_suite_summary = _run_real_pytest(
                patched_repo,
                ["tests"],
                cache_dir=cache_dir,
                basetemp=self._sandbox_root / "tmp_p_full",
            )
        return p2p_sum, f2p_sum

    def run_sandbox_verification(
        self,
        spec: TaskSpecification,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        paths: FactoryPaths,
        *,
        verify_full_suite: bool = True,
    ) -> tuple[StageCValidationReport, list[str], list[str]]:
        cache_dir = self._sandbox_root / "pytest_cache"
        f2p_nodes, p2p_nodes, baseline_p2p, baseline_f2p = self._run_unpatched_checks(
            spec, tests_bundle, paths.repo_dir, cache_dir
        )
        patched_p2p, patched_f2p = self._run_patched_checks(
            spec,
            patch,
            tests_bundle,
            paths.repo_dir,
            cache_dir,
            verify_full_suite=verify_full_suite,
        )
        passed = (
            baseline_p2p.exit_code == 0
            and baseline_f2p.exit_code == 1
            and baseline_f2p.passed == 0
            and baseline_f2p.failed == len(f2p_nodes)
            and patched_p2p.exit_code == 0
            and patched_p2p.failed == 0
            and patched_f2p.exit_code == 0
            and patched_f2p.passed == len(f2p_nodes)
            and patched_f2p.failed == 0
            and (self.full_suite_summary is None or self.full_suite_summary.exit_code == 0)
        )
        report = StageCValidationReport(
            slug=spec.slug,
            base_commit=spec.base_commit,
            execution_environment=f"subprocess:{sys.executable}",
            patch_applies_cleanly=True,
            baseline_p2p=baseline_p2p,
            baseline_f2p=baseline_f2p,
            patched_p2p=patched_p2p,
            patched_f2p=patched_f2p,
            passed=passed,
        )
        return report, f2p_nodes, p2p_nodes


def test_generic_offline_registry_reports_missing_patch_and_test_capability(
    tmp_path: Path,
) -> None:
    """Confirm generic offline registry builds spec cleanly and surfaces missing synth."""
    repo_dir, base_sha = _init_greeter_git_repo(tmp_path)
    profile = _analyze_greeter_repo(repo_dir, base_sha, tmp_path / "collect_cache")
    candidate = _unseen_salutation_feature()

    registry = build_generic_strategy_registry()
    client = DisabledLLMClient()
    spec = registry.resolve_spec_strategy(candidate, profile).synthesize_specification(
        candidate, profile, llm_client=client
    )
    assert spec.slug == "custom-salutation-prefix"
    assert spec.generation_mode == "deterministic_generic_candidate"

    with pytest.raises(StrategyNotFoundError):
        registry.resolve_patch_strategy(spec).synthesize_patch(spec, repo_dir, llm_client=client)
    with pytest.raises(StrategyNotFoundError):
        registry.resolve_test_strategy(spec, profile).synthesize_tests(
            spec,
            profile,
            mandatory_regression_files=("tests/test_greeter.py",),
            llm_client=client,
        )


def test_greeter_repo_real_subprocess_runtime_integration(tmp_path: Path) -> None:
    """Execute genuine baseline-fail / patched-pass pytest integration via real subprocesses."""
    repo_dir, base_sha = _init_greeter_git_repo(tmp_path)
    profile = _analyze_greeter_repo(repo_dir, base_sha, tmp_path / "collect_cache")
    candidate = _unseen_salutation_feature()

    initial_reg = _run_real_pytest(
        repo_dir,
        ["tests/test_greeter.py"],
        cache_dir=tmp_path / "init_cache",
        basetemp=tmp_path / "init_tmp",
    )
    assert initial_reg.exit_code == 0
    assert initial_reg.passed == 2
    assert initial_reg.failed == 0

    registry = StrategyRegistry()
    registry.register_spec_strategy(GenericPythonSpecStrategy())
    registry.register_patch_strategy(_DeterministicSalutationPatchStrategy())
    registry.register_test_strategy(_DeterministicSalutationTestStrategy())

    adapter = _RealSubprocessRepoAdapter(
        profile, [candidate], sandbox_root=tmp_path / "sandbox"
    )
    engine = TaskGenerationEngine(adapter=adapter, registry=registry)
    paths = FactoryPaths(
        root_dir=tmp_path,
        repo_dir=repo_dir,
        click_python=Path(sys.executable),
        workspace_dir=tmp_path / "ws",
        pytest_cache_dir=tmp_path / "pcache",
        pytest_tmp_dir=tmp_path / "ptmp",
        analysis_output_dir=tmp_path / "analysis",
    )
    report = engine.run_pipeline(
        paths,
        TargetRepoPolicy(repo_url=profile.repo_url, expected_tag="0.1.0", base_commit=base_sha),
        target_count=1,
        verify_in_sandbox=True,
        verify_full_suite=True,
    )

    task = report.tasks[0]
    sc = task.stage_c
    assert sc.patch_applies_cleanly is True

    assert sc.baseline_p2p.exit_code == 0
    assert sc.baseline_p2p.passed == 2
    assert sc.baseline_p2p.failed == 0
    assert sc.baseline_f2p.exit_code == 1
    assert sc.baseline_f2p.passed == 0
    assert sc.baseline_f2p.failed == 3
    assert "SyntaxError" not in sc.baseline_f2p.stdout_tail
    assert "ImportError" not in sc.baseline_f2p.stdout_tail
    assert "unexpected keyword argument 'salutation'" in sc.baseline_f2p.stdout_tail

    assert sc.patched_f2p.exit_code == 0
    assert sc.patched_f2p.passed == 3
    assert sc.patched_f2p.failed == 0
    assert sc.patched_p2p.exit_code == 0
    assert sc.patched_p2p.passed == 2
    assert sc.patched_p2p.failed == 0
    assert adapter.full_suite_summary is not None
    assert adapter.full_suite_summary.exit_code == 0
    assert adapter.full_suite_summary.passed == 5
    assert adapter.full_suite_summary.failed == 0
    assert len(task.tests.fail_to_pass_ids) == 3
    assert len(task.tests.pass_to_pass_ids) == 2
    assert sc.passed is True
    assert report.all_passed is True

    assert task.specification.provenance is not None
    assert task.specification.provenance.strategy_id == "generic_python_spec"
    assert _private_symbols_added_by_patch(task.patch.patch_text) == ["_validate_salutation"]
    assert "_validate_salutation" not in task.tests.test_source
    assert "inspect" not in task.tests.test_source
    assert "solution.patch" not in task.tests.test_source

    assert get_working_tree_status(repo_dir) == []
