"""Layer A feature discovery, AST opportunity scanner, bug-fix exclusion, and novelty checks."""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from code_factory.analyzer.models import ModuleAnalysis, RepoProfile
from code_factory.ideation.llm_client import (
    LLMClient,
    LLMMessage,
    _strip_json_fences,
)
from code_factory.ideation.models import (
    EvaluatedCandidate,
    FeatureCandidate,
    GateDecision,
    NoveltyEvidence,
    NoveltyProbe,
)

_DISALLOWED_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bug-fix terminology", re.compile(r"\bbug[- ]?fix(?:es)?\b", re.IGNORECASE)),
    (
        "fix-defect wording",
        re.compile(
            r"\bfix(?:es|ing)?\s+(?:a\s+|an\s+|the\s+)?"
            r"(?:bug|crash|error|exception|issue|regression|typo|failure)\b",
            re.IGNORECASE,
        ),
    ),
    ("regression terminology", re.compile(r"\bregression(?:s)?\b", re.IGNORECASE)),
    ("crash-fix terminology", re.compile(r"\bcrash(?:es|ing)?\b", re.IGNORECASE)),
    (
        "refactor-only terminology",
        re.compile(r"\brefactor(?:ing)?[- ]only\b", re.IGNORECASE),
    ),
    (
        "cleanup-only terminology",
        re.compile(r"\b(?:code\s+)?cleanup[- ]only\b", re.IGNORECASE),
    ),
)


class StructuredCandidatesPayload(BaseModel):
    """Validated JSON schema for optional LLM-generated candidate feature proposals."""

    model_config = ConfigDict(frozen=True)

    candidates: list[FeatureCandidate] = Field(default_factory=list)

    @classmethod
    def parse_json_response(cls, raw_text: str) -> StructuredCandidatesPayload:
        data = json.loads(_strip_json_fences(raw_text))
        return cls.model_validate(data)


def evaluate_bug_fix_gate(candidate: FeatureCandidate) -> GateDecision:
    """Reject bug-fix, regression-fix, crash-fix, and refactor-only proposals."""
    reasons: list[str] = []
    if candidate.is_bug_fix or candidate.proposal_kind != "net_new_feature":
        reasons.append(
            f"Candidate kind {candidate.proposal_kind!r} (is_bug_fix={candidate.is_bug_fix}) "
            "is disallowed; only net_new_feature proposals are eligible."
        )

    combined_text = "\n".join(
        [
            candidate.title,
            candidate.summary,
            candidate.rationale,
            *candidate.acceptance_criteria,
        ]
    )
    for label, pattern in _DISALLOWED_TEXT_PATTERNS:
        if pattern.search(combined_text):
            reasons.append(f"Disallowed {label} detected in proposal text.")

    if not candidate.new_public_api:
        reasons.append(
            "Candidate introduces no new public API surface "
            "(fails net-new feature requirement)."
        )
    if len(candidate.acceptance_criteria) < 3:
        reasons.append("Candidate must define at least 3 testable acceptance criteria.")

    return GateDecision(passed=not reasons, reasons=reasons)


def _index_all_module_symbols(profile: RepoProfile) -> set[str]:
    names: set[str] = set(profile.invariants.root_reexports.keys())
    names.update(profile.invariants.deprecated_lazy_exports)
    for mod in profile.modules:
        names.update(mod.public_symbols)
        for cls in mod.classes:
            names.add(cls.name)
            names.add(f"{mod.module_name}.{cls.name}")
            for attr in cls.class_attributes:
                names.add(f"{cls.name}.{attr}")
                names.add(f"{mod.module_name}.{cls.name}.{attr}")
            for method in cls.methods:
                names.add(method.qualname)
                names.add(f"{mod.module_name}.{method.qualname}")
        for func in mod.functions:
            names.add(func.name)
            names.add(f"{mod.module_name}.{func.name}")
    return names


def _search_source_terms(repo_dir: Path, terms: list[str]) -> list[str]:
    """Search for exact word-boundary identifier matches across tracked Python sources."""
    src_dir = repo_dir / "src"
    if not src_dir.is_dir() or not terms:
        return []
    hits: list[str] = []
    py_files = sorted(src_dir.rglob("*.py"))
    for term in terms:
        pattern = re.compile(rf"\b{re.escape(term)}\b")
        hit = _find_first_term_match(py_files, pattern)
        if hit is not None:
            hits.append(hit)
    return hits


def _find_first_term_match(py_files: list[Path], pattern: re.Pattern[str]) -> str | None:
    for py_file in py_files:
        for line_no, line in enumerate(
            py_file.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if pattern.search(line):
                return f"{py_file.name}:{line_no}: {line.strip()}"
    return None


def _search_changes_terms(profile: RepoProfile, terms: list[str]) -> list[str]:
    """Search parsed CHANGES.md bullets cleanly using word boundaries."""
    if not terms:
        return []
    hits: list[str] = []
    for term in terms:
        pattern = re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)
        for release in profile.changes_history:
            match = next((b for b in release.bullets if pattern.search(b)), None)
            if match is not None:
                hits.append(f"v{release.version}: {match[:100]}")
    return hits


def _build_novelty_justification(
    head_commit: str,
    probe: NoveltyProbe,
    checked_params: list[str],
    existing_symbol_hits: list[str],
    existing_param_hits: list[str],
    source_hits: list[str],
    changes_hits: list[str],
) -> tuple[bool, str]:
    is_novel = not (
        existing_symbol_hits or existing_param_hits or source_hits or changes_hits
    )
    if is_novel:
        return True, (
            f"Verified absent in {head_commit[:10]}: "
            f"{len(probe.symbol_checks)} checked symbol(s), "
            f"{len(checked_params)} signature parameter(s), "
            f"{len(probe.source_terms)} source term(s), and "
            f"{len(probe.changes_terms)} CHANGES.md term(s) produced zero matches."
        )
    parts: list[str] = []
    if existing_symbol_hits:
        parts.append(f"existing symbols={existing_symbol_hits}")
    if existing_param_hits:
        parts.append(f"existing params={existing_param_hits}")
    if source_hits:
        parts.append(f"source hits={source_hits[:3]}")
    if changes_hits:
        parts.append(f"CHANGES hits={changes_hits[:3]}")
    return False, "Rejected as already implemented or mentioned: " + "; ".join(parts)


def verify_candidate_novelty(
    candidate: FeatureCandidate,
    profile: RepoProfile,
    repo_dir: Path,
) -> NoveltyEvidence:
    """Verify empirically against AST symbols and changelog that candidate is absent."""
    existing_symbols = _index_all_module_symbols(profile)
    symbol_hits = [s for s in candidate.probe.symbol_checks if s in existing_symbols]

    checked_params: list[str] = []
    param_hits: list[str] = []
    for mod_name, symbol_path, param_name in candidate.probe.parameter_checks:
        formatted = f"{mod_name}:{symbol_path}({param_name})"
        checked_params.append(formatted)
        if profile.parameter_exists(mod_name, symbol_path, param_name):
            param_hits.append(formatted)

    source_hits = _search_source_terms(repo_dir, candidate.probe.source_terms)
    changes_hits = _search_changes_terms(profile, candidate.probe.changes_terms)
    is_novel, justification = _build_novelty_justification(
        profile.integrity.head_commit,
        candidate.probe,
        checked_params,
        symbol_hits,
        param_hits,
        source_hits,
        changes_hits,
    )
    return NoveltyEvidence(
        checked_symbols=list(candidate.probe.symbol_checks),
        existing_symbol_hits=symbol_hits,
        checked_parameters=checked_params,
        existing_parameter_hits=param_hits,
        checked_source_terms=list(candidate.probe.source_terms),
        source_term_hits=source_hits,
        changes_term_hits=changes_hits,
        is_novel=is_novel,
        justification=justification,
    )


def discover_ast_extension_opportunities(profile: RepoProfile) -> list[FeatureCandidate]:
    """Scan RepoProfile generically for missing structured introspection methods."""
    opportunities: list[FeatureCandidate] = []
    for mod in profile.modules:
        candidate = _candidate_for_missing_summary_method(mod)
        if candidate is not None:
            opportunities.append(candidate)
    return opportunities


def _candidate_for_missing_summary_method(mod: ModuleAnalysis) -> FeatureCandidate | None:
    for cls in mod.classes:
        if not cls.is_public or cls.name.endswith("Error") or cls.name.endswith("Exception"):
            continue
        method_names = {m.name for m in cls.methods}
        if "to_dict" in method_names or "to_info_dict" in method_names:
            continue
        slug = f"{mod.module_name.replace('.', '-')}-{cls.name.lower()}-to-dict"
        return FeatureCandidate(
            slug=slug,
            title=f"Add structured to_dict introspection on {cls.name}",
            subsystem=mod.subsystem,
            archetype="structured_introspection_export",
            api_surface_pattern="class_introspection_method",
            difficulty="medium",
            summary=f"Add `to_dict(self) -> dict[str, Any]` on `{cls.name}` for JSON inspection.",
            rationale=f"`{cls.name}` exposes public state without a structured dictionary export.",
            target_files=[mod.relative_path],
            target_symbols=[f"{mod.module_name}.{cls.name}.to_dict"],
            new_public_api=[f"{cls.name}.to_dict(self) -> dict[str, Any]"],
            acceptance_criteria=[
                f"`{cls.name}.to_dict()` returns a JSON-serializable dict of public config.",
                f"Calling `to_dict()` does not mutate `{cls.name}` instance state.",
                f"Existing `{cls.name}` methods and public behavior remain preserved.",
            ],
            probe=NoveltyProbe(
                symbol_checks=[f"{cls.name}.to_dict"],
                source_terms=[f"{cls.name}.to_dict"],
            ),
            detector_evidence=f"{mod.module_name}.{cls.name} methods={sorted(method_names)}.",
        )
    return None


def discover_feature_candidates(
    profile: RepoProfile, repo_dir: Path
) -> list[FeatureCandidate]:
    """Default Click discovery entry point delegating to Click's Layer B candidate detectors."""
    from code_factory.adapters.click_candidates import discover_click_candidates

    return discover_click_candidates(profile, repo_dir)


def _discover_via_llm(
    profile: RepoProfile, llm_client: LLMClient
) -> list[FeatureCandidate]:
    mod_lines = [
        f"- {m.module_name} ({m.relative_path}, {m.subsystem}): {[c.name for c in m.classes[:8]]}"
        for m in profile.modules[:20]
    ]
    messages = [
        LLMMessage(
            role="system",
            content=(
                "Propose net-new non-bug-fix feature candidates as JSON matching "
                "StructuredCandidatesPayload {candidates: [...]}. Never propose bug fixes."
            ),
        ),
        LLMMessage(
            role="user",
            content="Analyzed Repository Modules:\n" + "\n".join(mod_lines),
        ),
    ]
    raw_text, _prov = llm_client.generate_text("feature_discovery", messages)
    return StructuredCandidatesPayload.parse_json_response(raw_text).candidates


def _append_unique(
    target: list[FeatureCandidate],
    seen: set[str],
    additions: list[FeatureCandidate],
) -> None:
    for item in additions:
        if item.slug not in seen:
            target.append(item)
            seen.add(item.slug)


def _collect_candidate_pool(
    profile: RepoProfile,
    repo_dir: Path,
    *,
    extra_candidates: list[FeatureCandidate] | None,
    base_candidates: list[FeatureCandidate] | None,
    llm_client: LLMClient | None,
    include_generic_ast: bool,
) -> list[FeatureCandidate]:
    candidates = (
        list(base_candidates)
        if base_candidates is not None
        else discover_feature_candidates(profile, repo_dir)
    )
    seen = {c.slug for c in candidates}
    if include_generic_ast:
        _append_unique(candidates, seen, discover_ast_extension_opportunities(profile))
    if llm_client is not None and llm_client.is_configured():
        _append_unique(candidates, seen, _safe_llm_candidates(profile, llm_client))
    if extra_candidates:
        candidates.extend(extra_candidates)
    return candidates


def _safe_llm_candidates(profile: RepoProfile, llm_client: LLMClient) -> list[FeatureCandidate]:
    try:
        return _discover_via_llm(profile, llm_client)
    except Exception:
        return []


def discover_and_evaluate(
    profile: RepoProfile,
    repo_dir: Path,
    extra_candidates: list[FeatureCandidate] | None = None,
    *,
    base_candidates: list[FeatureCandidate] | None = None,
    llm_client: LLMClient | None = None,
    include_generic_ast: bool = False,
) -> list[EvaluatedCandidate]:
    """Evaluate base, optional LLM, generic AST, and extra candidates through strict gates."""
    candidates = _collect_candidate_pool(
        profile,
        repo_dir,
        extra_candidates=extra_candidates,
        base_candidates=base_candidates,
        llm_client=llm_client,
        include_generic_ast=include_generic_ast,
    )
    evaluated: list[EvaluatedCandidate] = []
    for candidate in candidates:
        gate = evaluate_bug_fix_gate(candidate)
        novelty = verify_candidate_novelty(candidate, profile, repo_dir)
        evaluated.append(
            EvaluatedCandidate(
                candidate=candidate,
                bug_fix_gate=gate,
                novelty_evidence=novelty,
                accepted=gate.passed and novelty.is_novel,
            )
        )
    return evaluated
