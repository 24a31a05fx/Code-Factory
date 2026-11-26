"""Tests proving reusable Layer A engine, pluggable Layer C strategies, and real LLM consumption."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from code_factory.adapters.base import read_git_blob
from code_factory.adapters.click_adapter import ClickRepositoryAdapter
from code_factory.analyzer.models import (
    ClassSymbol,
    FunctionSymbol,
    ModuleAnalysis,
    ParameterSpec,
    PyprojectSummary,
    RepoProfile,
    TestInventory,
    UpstreamInvariants,
)
from code_factory.config import DEFAULT_BASE_COMMIT, FactoryPaths, TargetRepoPolicy
from code_factory.engine import TaskGenerationEngine
from code_factory.git_ops import RepoIntegrityReport
from code_factory.ideation.discovery import (
    discover_and_evaluate,
    discover_ast_extension_opportunities,
)
from code_factory.ideation.llm_client import (
    GenerationProvenance,
    LLMClient,
    LLMMessage,
    LLMProvenanceRecord,
    StructuredPatchPayload,
    StructuredTestPayload,
)
from code_factory.ideation.models import FeatureCandidate, NoveltyProbe
from code_factory.phase2_runner import run_phase2_analysis
from code_factory.strategies.base import ArtifactValidationError, StrategyRegistry
from code_factory.strategies.defaults import (
    build_default_click_registry,
    build_generic_strategy_registry,
)
from code_factory.strategies.patch_validator import (
    build_unified_diff_for_updates,
    validate_patch_candidate,
)
from code_factory.strategies.test_validator import validate_feature_tests_candidate
from code_factory.synthesis.models import (
    FeatureTestBundle,
    ReferencePatch,
    StageCValidationReport,
    TaskSpecification,
)
from code_factory.synthesis.patch_generator import (
    PatchGenerationError,
    generate_reference_patch,
)
from code_factory.synthesis.test_generator import generate_feature_tests


def _init_sample_python_repo(tmp_path: Path) -> tuple[Path, str]:
    """Create a brand-new standalone Git Python repo unrelated to Click."""
    repo = tmp_path / "greeter_repo"
    (repo / "src" / "greeter").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    (repo / "src" / "greeter" / "__init__.py").write_text(
        '"""Simple greeter package."""\n\n'
        "def format_greeting(name: str) -> str:\n"
        '    return f"Hello, {name}!"\n',
        encoding="utf-8",
        newline="\n",
    )
    (repo / "tests" / "test_greeter.py").write_text(
        "from greeter import format_greeting\n\n"
        "def test_basic_greeting() -> None:\n"
        '    assert format_greeting("World") == "Hello, World!"\n',
        encoding="utf-8",
        newline="\n",
    )

    for cmd in (
        ["git", "init", "-q"],
        ["git", "config", "core.autocrlf", "false"],
        ["git", "config", "user.name", "Audit Test"],
        ["git", "config", "user.email", "audit@example.invalid"],
        ["git", "add", "."],
        ["git", "commit", "-q", "-m", "initial commit"],
    ):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)

    sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    return repo, sha


def _sample_profile(repo_dir: Path, base_sha: str) -> RepoProfile:
    mod = ModuleAnalysis(
        module_name="greeter.__init__",
        relative_path="src/greeter/__init__.py",
        subsystem="formatting",
        line_count=4,
        functions=[
            FunctionSymbol(
                name="format_greeting",
                qualname="format_greeting",
                line=3,
                end_line=4,
                parameters=[
                    ParameterSpec(name="name", kind="positional_or_keyword", annotation="str")
                ],
                return_annotation="str",
            )
        ],
        public_symbols=["format_greeting"],
    )
    return RepoProfile(
        repo_url="https://example.invalid/greeter",
        integrity=RepoIntegrityReport(
            repo_path=str(repo_dir),
            origin_url="https://example.invalid/greeter",
            head_commit=base_sha,
            checked_out_tags=["1.0.0"],
            is_clean=True,
            dirty_entries=[],
            verified_at_utc="2026-11-26T00:00:00+00:00",
        ),
        pyproject=PyprojectSummary(
            name="greeter",
            version="1.0.0",
            requires_python=">=3.12",
            build_backend="flit_core.buildapi",
        ),
        modules=[mod],
        invariants=UpstreamInvariants(),
        tests=TestInventory(
            total_files=1,
            pytest_files=1,
            typing_files=0,
            collected_total=1,
            selected_default_count=1,
            deselected_default_count=0,
            selected_node_ids=["tests/test_greeter.py::test_basic_greeting"],
            collection_command="pytest --collect-only -q",
            test_files_by_subsystem={"formatting": ["tests/test_greeter.py"]},
        ),
    )


def _unseen_salutation_candidate() -> FeatureCandidate:
    return FeatureCandidate(
        slug="custom-salutation-prefix",
        title="Configurable salutation prefix in format_greeting",
        subsystem="formatting",
        archetype="string_formatting_extension",
        api_surface_pattern="optional_keyword_parameter",
        difficulty="medium",
        summary="Extend format_greeting with an optional salutation prefix parameter.",
        rationale="Allows callers to specify custom greetings without wrapper helpers.",
        target_files=["src/greeter/__init__.py"],
        target_symbols=["greeter.format_greeting"],
        new_public_api=["format_greeting(name: str, *, salutation: str = 'Hello') -> str"],
        acceptance_criteria=[
            "Calling format_greeting('Ada') preserves 'Hello, Ada!'.",
            "Calling format_greeting('Ada', salutation='Hi') returns 'Hi, Ada!'.",
            "Empty salutation raises ValueError cleanly.",
        ],
        probe=NoveltyProbe(
            parameter_checks=[("greeter.__init__", "format_greeting", "salutation")],
            source_terms=["salutation"],
        ),
        detector_evidence="format_greeting takes only (name: str).",
    )


class _DummyRepoAdapter:
    """Custom non-Click RepositoryAdapter verifying zero Click coupling in Layer A engine."""

    adapter_id = "greeter-adapter"

    def __init__(self, profile: RepoProfile, candidates: list[FeatureCandidate]) -> None:
        self._profile = profile
        self._candidates = candidates

    def analyze_repository(
        self, paths: FactoryPaths, policy: TargetRepoPolicy, *, collect_nodes: bool = True
    ) -> RepoProfile:
        del paths, policy, collect_nodes
        return self._profile

    def discover_candidates(self, profile: RepoProfile, repo_dir: Path) -> list[FeatureCandidate]:
        del profile, repo_dir
        return list(self._candidates)

    def mandatory_regression_files(self) -> tuple[str, ...]:
        return ()

    def run_sandbox_verification(
        self,
        spec: TaskSpecification,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        paths: FactoryPaths,
        *,
        verify_full_suite: bool = True,
    ) -> tuple[StageCValidationReport, list[str], list[str]]:
        del paths, verify_full_suite
        report = StageCValidationReport(
            slug=spec.slug,
            base_commit=spec.base_commit,
            execution_environment="mock_sandbox",
            patch_applies_cleanly=patch.apply_check_passed,
            baseline_p2p={"command": "pytest", "exit_code": 0, "passed": 1},  # type: ignore[arg-type]
            baseline_f2p={  # type: ignore[arg-type]
                "command": "pytest",
                "exit_code": 1,
                "failed": len(tests_bundle.fail_to_pass_ids),
            },
            patched_p2p={"command": "pytest", "exit_code": 0, "passed": 1},  # type: ignore[arg-type]
            patched_f2p={  # type: ignore[arg-type]
                "command": "pytest",
                "exit_code": 0,
                "passed": len(tests_bundle.fail_to_pass_ids),
            },
            passed=True,
        )
        return report, tests_bundle.fail_to_pass_ids, tests_bundle.pass_to_pass_ids


class _CustomSalutationStrategy:
    """Pluggable third-party FeatureStrategy handling `optional_keyword_parameter` archetype."""

    strategy_id = "custom_salutation_strategy"

    def supports(self, candidate: FeatureCandidate, profile: RepoProfile) -> bool:
        del profile
        return candidate.api_surface_pattern == "optional_keyword_parameter"

    def build_specification(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        *,
        llm_client: LLMClient | None = None,
    ) -> TaskSpecification:
        del llm_client
        from code_factory.strategies.generic_specs import GenericPythonSpecStrategy

        return GenericPythonSpecStrategy().synthesize_specification(candidate, profile)

    def build_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
    ) -> ReferencePatch:
        del llm_client
        rel = spec.relevant_modules[0]
        orig = read_git_blob(repo_dir, spec.base_commit, rel)
        updated = (
            '"""Simple greeter package."""\n\n'
            "def format_greeting(name: str, *, salutation: str = 'Hello') -> str:\n"
            "    if not salutation:\n"
            "        raise ValueError('salutation cannot be empty')\n"
            '    return f"{salutation}, {name}!"\n'
        )
        diff = build_unified_diff_for_updates({rel: orig}, {rel: updated}, ordered_files=[rel])
        return ReferencePatch(
            slug=spec.slug,
            base_commit=spec.base_commit,
            modified_files=[rel],
            patch_text=diff,
            apply_check_passed=True,
            generator_mode=f"deterministic:{self.strategy_id}",
            provenance=GenerationProvenance(
                stage="patch",
                strategy_id=self.strategy_id,
                mode="deterministic",
            ),
        )

    def build_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
    ) -> FeatureTestBundle:
        del mandatory_regression_files, llm_client
        src = (
            "import pytest\n"
            "from greeter import format_greeting\n\n"
            "def test_custom_salutation_and_validation() -> None:\n"
            "    assert format_greeting('Ada') == 'Hello, Ada!'\n"
            "    assert format_greeting('Ada', salutation='Hi') == 'Hi, Ada!'\n"
            "    with pytest.raises(ValueError):\n"
            "        format_greeting('Ada', salutation='')\n"
        )
        fname = "test_feature_custom_salutation.py"
        return FeatureTestBundle(
            slug=spec.slug,
            test_filename=fname,
            test_source=src,
            fail_to_pass_ids=[f"tests/{fname}::test_custom_salutation_and_validation"],
            relevant_pass_to_pass_files=list(spec.relevant_regression_tests),
            pass_to_pass_ids=list(profile.tests.selected_node_ids),
            generator_mode=f"deterministic:{self.strategy_id}",
            provenance=GenerationProvenance(
                stage="tests",
                strategy_id=self.strategy_id,
                mode="deterministic",
            ),
        )


class _RoutedMockLLMClient:
    """Mock LLM returning distinct structured JSON payloads per synthesis stage."""

    def __init__(self, responses_by_stage: dict[str, str]) -> None:
        self.responses = responses_by_stage
        self.calls: list[str] = []

    def is_configured(self) -> bool:
        return True

    def generate_text(
        self, stage: str, messages: list[LLMMessage]
    ) -> tuple[str, LLMProvenanceRecord]:
        self.calls.append(stage)
        raw = self.responses[stage]
        return raw, LLMProvenanceRecord(
            stage=stage,
            provider="mock_llm",
            model="mock-model-v1",
            prompt_chars=sum(len(m.content) for m in messages),
            response_chars=len(raw),
            used_external_llm=True,
        )


def test_pluggable_strategy_handles_unseen_candidate_without_core_slug_checks(
    tmp_path: Path,
) -> None:
    repo_dir, base_sha = _init_sample_python_repo(tmp_path)
    profile = _sample_profile(repo_dir, base_sha)
    candidate = _unseen_salutation_candidate()

    registry = StrategyRegistry()
    registry.register_feature_strategy(_CustomSalutationStrategy())
    adapter = _DummyRepoAdapter(profile, [candidate])
    engine = TaskGenerationEngine(adapter=adapter, registry=registry)

    paths = FactoryPaths(
        root_dir=tmp_path,
        repo_dir=repo_dir,
        click_python=Path("unused"),
        workspace_dir=tmp_path / "ws",
        pytest_cache_dir=tmp_path / "cache",
        pytest_tmp_dir=tmp_path / "tmp",
        analysis_output_dir=tmp_path / "analysis",
    )
    report = engine.run_pipeline(
        paths,
        TargetRepoPolicy(repo_url=profile.repo_url, expected_tag="1.0.0", base_commit=base_sha),
        target_count=1,
        verify_in_sandbox=True,
    )
    assert report.all_passed is True
    assert report.selected_slugs == ["custom-salutation-prefix"]
    task = report.tasks[0]
    assert task.specification.base_commit == base_sha
    assert task.patch.apply_check_passed is True
    assert task.patch.provenance is not None
    assert task.patch.provenance.strategy_id == "custom_salutation_strategy"
    assert task.tests.fail_to_pass_ids == [
        "tests/test_feature_custom_salutation.py::test_custom_salutation_and_validation"
    ]


def test_engine_actually_consumes_mocked_llm_for_spec_patch_and_tests(
    tmp_path: Path,
) -> None:
    repo_dir, base_sha = _init_sample_python_repo(tmp_path)
    profile = _sample_profile(repo_dir, base_sha)
    candidate = _unseen_salutation_candidate()

    llm_updated_source = (
        '"""Simple greeter package (LLM)."""\n\n'
        "def format_greeting(name: str, *, salutation: str = 'Hello') -> str:\n"
        "    if not salutation.strip():\n"
        "        raise ValueError('empty salutation')\n"
        '    return f"{salutation}, {name}!"\n'
    )
    llm_test_source = (
        "import pytest\n"
        "from greeter import format_greeting\n\n"
        "def test_llm_salutation_contract() -> None:\n"
        "    assert format_greeting('Bob', salutation='Hey') == 'Hey, Bob!'\n"
        "    with pytest.raises(ValueError):\n"
        "        format_greeting('Bob', salutation='   ')\n"
    )
    mock_llm = _RoutedMockLLMClient(
        {
            "spec_generator": json.dumps(
                {
                    "problem_statement": "LLM-authored greeting extension problem.",
                    "objective": "Support configurable salutation parameter.",
                    "requirements": ["Add keyword salutation argument with default Hello."],
                    "acceptance_criteria": ["1. Rejects blank salutation strings."],
                }
            ),
            "patch_generator": json.dumps(
                {
                    "modified_files": ["src/greeter/__init__.py"],
                    "file_updates": [
                        {
                            "path": "src/greeter/__init__.py",
                            "updated_source": llm_updated_source,
                        }
                    ],
                    "summary": "Add salutation validation.",
                }
            ),
            "test_generator": json.dumps(
                {
                    "test_filename": "test_feature_llm_salutation.py",
                    "test_source": llm_test_source,
                    "relevant_pass_to_pass_files": ["tests/test_greeter.py"],
                }
            ),
        }
    )

    engine = TaskGenerationEngine(
        adapter=_DummyRepoAdapter(profile, [candidate]),
        registry=build_generic_strategy_registry(),
        llm_client=mock_llm,
    )
    spec, patch, tests = engine.synthesize_task(
        candidate, profile, repo_dir, allow_llm_fallback=False
    )

    assert mock_llm.calls == ["spec_generator", "patch_generator", "test_generator"]
    assert "LLM-authored greeting extension problem." in spec.instruction_markdown
    assert spec.generation_mode == "llm:mock_llm:mock-model-v1"
    assert spec.provenance is not None and spec.provenance.mode == "llm"

    assert "+    if not salutation.strip():" in patch.patch_text
    assert patch.apply_check_passed is True
    assert patch.generator_mode == "llm:mock_llm:mock-model-v1"
    assert patch.provenance is not None and patch.provenance.mode == "llm"

    assert tests.test_filename == "test_feature_llm_salutation.py"
    assert "test_llm_salutation_contract" in tests.test_source
    assert tests.generator_mode == "llm:mock_llm:mock-model-v1"
    assert tests.provenance is not None and tests.provenance.mode == "llm"

    # Also prove consumed unified_diff mode (not only file_updates) applies & passes
    raw_diff_llm = _RoutedMockLLMClient(
        {
            "spec_generator": mock_llm.responses["spec_generator"],
            "patch_generator": json.dumps(
                {
                    "modified_files": ["src/greeter/__init__.py"],
                    "unified_diff": patch.patch_text,
                    "summary": "Direct diff response.",
                }
            ),
            "test_generator": mock_llm.responses["test_generator"],
        }
    )
    _sp2, patch_via_diff, _ts2 = TaskGenerationEngine(
        adapter=_DummyRepoAdapter(profile, [candidate]),
        registry=build_generic_strategy_registry(),
        llm_client=raw_diff_llm,
    ).synthesize_task(candidate, profile, repo_dir, allow_llm_fallback=False)
    assert patch_via_diff.patch_text == patch.patch_text
    assert patch_via_diff.provenance is not None
    assert patch_via_diff.provenance.mode == "llm"


def test_patch_and_test_validators_reject_unsafe_and_dependent_outputs(
    tmp_path: Path,
) -> None:
    repo_dir, base_sha = _init_sample_python_repo(tmp_path)
    profile = _sample_profile(repo_dir, base_sha)
    candidate = _unseen_salutation_candidate()

    bad_syntax_patch = (
        "diff --git a/src/greeter/__init__.py b/src/greeter/__init__.py\n"
        "--- a/src/greeter/__init__.py\n"
        "+++ b/src/greeter/__init__.py\n"
        "@@ -2,3 +2,3 @@\n"
        " \n"
        "-def format_greeting(name: str) -> str:\n"
        "+def format_greeting(name: str -> str:\n"
        '     return f"Hello, {name}!"\n'
    )
    ok_syn, errs_syn = validate_patch_candidate(
        repo_dir=repo_dir,
        base_commit=base_sha,
        allowed_modules=["src/greeter/__init__.py"],
        patch_text=bad_syntax_patch,
        declared_modified_files=["src/greeter/__init__.py"],
    )
    assert ok_syn is False
    assert any("syntax" in e.lower() for e in errs_syn)

    # Rejects corrupt patch failing git apply --check
    ok_corrupt, errs_corrupt = validate_patch_candidate(
        repo_dir=repo_dir,
        base_commit=base_sha,
        allowed_modules=["src/greeter/__init__.py"],
        patch_text=(
            "diff --git a/src/greeter/__init__.py b/src/greeter/__init__.py\n"
            "--- a/src/greeter/__init__.py\n"
            "+++ b/src/greeter/__init__.py\n"
            "@@ -1 +1 @@\n-MISSING LINE\n+replacement\n"
        ),
        declared_modified_files=["src/greeter/__init__.py"],
    )
    assert ok_corrupt is False
    assert any("git apply" in e.lower() for e in errs_corrupt)

    # Rejects modifying tests/ directory
    ok_tst, errs_tst = validate_patch_candidate(
        repo_dir=repo_dir,
        base_commit=base_sha,
        allowed_modules=["src/greeter/__init__.py"],
        patch_text=(
            "diff --git a/tests/test_greeter.py b/tests/test_greeter.py\n"
            "--- a/tests/test_greeter.py\n"
            "+++ b/tests/test_greeter.py\n@@ -1 +1 @@\n-x\n+y\n"
        ),
        declared_modified_files=["tests/test_greeter.py"],
    )
    assert ok_tst is False
    assert any("test or git" in e for e in errs_tst)

    # Rejects feature tests that depend on patch internals or solution.patch
    engine = TaskGenerationEngine(
        adapter=_DummyRepoAdapter(profile, [candidate]),
        registry=build_generic_strategy_registry(),
    )
    spec = engine.registry.resolve_spec_strategy(candidate, profile).synthesize_specification(
        candidate, profile
    )

    leaky_ok, _ids, leaky_errs = validate_feature_tests_candidate(
        test_filename="test_feature_leaky.py",
        test_source="def test_cheat():\n    x = '/solution/solution.patch'\n    assert x\n",
        spec=spec,
    )
    assert leaky_ok is False
    assert any("forbidden artifact" in e for e in leaky_errs)

    dep_ok, _ids2, dep_errs = validate_feature_tests_candidate(
        test_filename="test_feature_dep.py",
        test_source=(
            "from greeter import _internal_patch_helper\n\n"
            "def test_calls_internal():\n"
            "    assert _internal_patch_helper()\n"
        ),
        spec=spec,
        forbidden_symbols=["_internal_patch_helper"],
    )
    assert dep_ok is False
    assert any("_internal_patch_helper" in e for e in dep_errs)

    # StructuredPatchPayload rejects unsafe traversal paths
    with pytest.raises(ValueError):
        StructuredPatchPayload(modified_files=["../etc/passwd"], unified_diff="diff --git a/x b/x")
    with pytest.raises(ValueError):
        StructuredTestPayload(test_filename="../bad.py", test_source="def test_a(): pass\n")


def test_llm_failure_records_honest_deterministic_fallback_provenance() -> None:
    paths = FactoryPaths.from_root()
    phase2 = run_phase2_analysis(paths, collect_nodes=False, write_artifacts=False)
    profile = phase2.repo_profile
    cand = next(
        e.candidate
        for e in phase2.evaluated_candidates
        if e.candidate.slug == "env-color-standards"
    )
    spec = build_default_click_registry().resolve_spec_strategy(
        cand, profile
    ).synthesize_specification(cand, profile)

    # Broken/invalid LLM responses on a Click candidate must NOT claim llm mode!
    broken_llm = _RoutedMockLLMClient(
        {
            "spec_generator": "not-json",
            "patch_generator": json.dumps(
                {
                    "modified_files": ["src/click/globals.py"],
                    "file_updates": [
                        {"path": "src/click/globals.py", "updated_source": "def broken(:"}
                    ],
                }
            ),
            "test_generator": json.dumps(
                {
                    "test_filename": "test_feature_bad.py",
                    "test_source": (
                        "from code_factory.synthesis import patch_generator\n"
                        "def test_x(): pass\n"
                    ),
                }
            ),
        }
    )

    fallback_spec = build_default_click_registry().resolve_spec_strategy(
        cand, profile
    ).synthesize_specification(cand, profile, llm_client=broken_llm, allow_fallback=True)
    assert fallback_spec.generation_mode.startswith("deterministic_fallback:")
    assert fallback_spec.provenance is not None
    assert fallback_spec.provenance.mode == "deterministic_fallback"
    assert fallback_spec.provenance.provider is None
    assert fallback_spec.provenance.fallback_reason is not None

    fallback_patch = generate_reference_patch(
        spec, paths.repo_dir, llm_client=broken_llm, allow_fallback=True
    )
    assert fallback_patch.apply_check_passed is True
    assert fallback_patch.generator_mode.startswith("deterministic_fallback:")
    assert fallback_patch.provenance is not None
    assert fallback_patch.provenance.mode == "deterministic_fallback"
    assert fallback_patch.provenance.provider is None
    assert fallback_patch.provenance.fallback_reason is not None

    fallback_tests = generate_feature_tests(
        spec, profile, llm_client=broken_llm, allow_fallback=True
    )
    assert fallback_tests.generator_mode.startswith("deterministic_fallback:")
    assert fallback_tests.provenance is not None
    assert fallback_tests.provenance.mode == "deterministic_fallback"
    assert fallback_tests.provenance.fallback_reason is not None

    # Disabling fallback raises rather than silently hiding broken LLM output
    with pytest.raises(PatchGenerationError):
        generate_reference_patch(spec, paths.repo_dir, llm_client=broken_llm, allow_fallback=False)


def test_generic_ast_discovery_and_click_adapter_contract(tmp_path: Path) -> None:
    repo_dir, base_sha = _init_sample_python_repo(tmp_path)
    mod_with_class = ModuleAnalysis(
        module_name="sample.config",
        relative_path="src/sample/config.py",
        subsystem="core_runtime",
        line_count=12,
        classes=[ClassSymbol(name="Settings", line=1, end_line=10, methods=[])],
        public_symbols=["Settings"],
    )
    generic_profile = _sample_profile(repo_dir, base_sha).model_copy(
        update={"modules": [mod_with_class]}
    )
    discovered = discover_ast_extension_opportunities(generic_profile)
    assert len(discovered) == 1
    assert discovered[0].slug == "sample-config-settings-to-dict"

    evaluated = discover_and_evaluate(
        generic_profile,
        repo_dir,
        base_candidates=discovered,
    )
    assert len(evaluated) == 1
    assert evaluated[0].accepted is True

    adapter = ClickRepositoryAdapter()
    assert adapter.adapter_id == "pallets-click"
    assert adapter.mandatory_regression_files() == (
        "tests/test_imports.py",
        "tests/test_info_dict.py",
    )
    paths = FactoryPaths.from_root()
    live_profile = adapter.analyze_repository(paths, TargetRepoPolicy(), collect_nodes=False)
    assert live_profile.integrity.head_commit == DEFAULT_BASE_COMMIT


def test_engine_rejects_llm_tests_referencing_private_patch_helper(
    tmp_path: Path,
) -> None:
    repo_dir, base_sha = _init_sample_python_repo(tmp_path)
    profile = _sample_profile(repo_dir, base_sha)
    candidate = _unseen_salutation_candidate()

    patched_with_private_helper = (
        '"""Simple greeter package."""\n\n'
        "def _normalize_salutation(raw: str) -> str:\n"
        "    return raw.strip()\n\n"
        "def format_greeting(name: str, *, salutation: str = 'Hello') -> str:\n"
        "    clean = _normalize_salutation(salutation)\n"
        '    return f"{clean}, {name}!"\n'
    )
    bad_llm = _RoutedMockLLMClient(
        {
            "spec_generator": json.dumps(
                {
                    "problem_statement": "Extend format_greeting.",
                    "objective": "Support salutation.",
                    "requirements": ["Keep backwards compat."],
                    "acceptance_criteria": ["1. Formats greeting."],
                }
            ),
            "patch_generator": json.dumps(
                {
                    "modified_files": ["src/greeter/__init__.py"],
                    "file_updates": [
                        {
                            "path": "src/greeter/__init__.py",
                            "updated_source": patched_with_private_helper,
                        }
                    ],
                    "summary": "Add _normalize_salutation helper.",
                }
            ),
            "test_generator": json.dumps(
                {
                    "test_filename": "test_feature_coupled.py",
                    "test_source": (
                        "from greeter import _normalize_salutation\n\n"
                        "def test_coupled_to_patch() -> None:\n"
                        "    assert _normalize_salutation(' Hi ') == 'Hi'\n"
                    ),
                }
            ),
        }
    )
    engine = TaskGenerationEngine(
        adapter=_DummyRepoAdapter(profile, [candidate]),
        registry=build_generic_strategy_registry(),
        llm_client=bad_llm,
    )
    with pytest.raises(ArtifactValidationError, match="_normalize_salutation"):
        engine.synthesize_task(candidate, profile, repo_dir, allow_llm_fallback=False)

