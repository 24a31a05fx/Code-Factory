"""Structured Pydantic models representing analyzed repository and test state."""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from code_factory.git_ops import GitCommitSummary, RepoIntegrityReport


class ImportRecord(BaseModel):
    """Single import statement captured with its execution scope."""

    model_config = ConfigDict(frozen=True)

    module: str
    names: list[str] = Field(default_factory=list)
    alias: str | None = None
    is_from: bool = False
    level: int = 0
    line: int
    scope: Literal["top_level", "type_checking", "deferred"] = "top_level"


class ParameterSpec(BaseModel):
    """Formal parameter specification extracted from a function signature."""

    model_config = ConfigDict(frozen=True)

    name: str
    kind: Literal[
        "positional_only",
        "positional_or_keyword",
        "var_positional",
        "keyword_only",
        "var_keyword",
    ]
    annotation: str | None = None
    default: str | None = None


class FunctionSymbol(BaseModel):
    """Top-level function or class method metadata."""

    model_config = ConfigDict(frozen=True)

    name: str
    qualname: str
    line: int
    end_line: int
    is_async: bool = False
    is_public: bool = True
    is_property: bool = False
    is_overload: bool = False
    decorators: list[str] = Field(default_factory=list)
    parameters: list[ParameterSpec] = Field(default_factory=list)
    return_annotation: str | None = None
    docstring: str | None = None


class ClassSymbol(BaseModel):
    """Class definition metadata including bases, attributes, and methods."""

    model_config = ConfigDict(frozen=True)

    name: str
    line: int
    end_line: int
    bases: list[str] = Field(default_factory=list)
    is_public: bool = True
    decorators: list[str] = Field(default_factory=list)
    class_attributes: list[str] = Field(default_factory=list)
    methods: list[FunctionSymbol] = Field(default_factory=list)
    docstring: str | None = None

    def get_method(self, method_name: str) -> FunctionSymbol | None:
        """Return the first non-overload method matching method_name, or any match."""
        fallback: FunctionSymbol | None = None
        for method in self.methods:
            if method.name == method_name:
                if not method.is_overload:
                    return method
                fallback = fallback or method
        return fallback


class ModuleAnalysis(BaseModel):
    """AST-derived analysis of one Click source module."""

    model_config = ConfigDict(frozen=True)

    module_name: str
    relative_path: str
    subsystem: str
    line_count: int
    module_docstring: str | None = None
    imports: list[ImportRecord] = Field(default_factory=list)
    internal_dependencies: list[str] = Field(default_factory=list)
    external_stdlib_imports_top_level: list[str] = Field(default_factory=list)
    external_stdlib_imports_deferred: list[str] = Field(default_factory=list)
    public_constants: list[str] = Field(default_factory=list)
    classes: list[ClassSymbol] = Field(default_factory=list)
    functions: list[FunctionSymbol] = Field(default_factory=list)
    public_symbols: list[str] = Field(default_factory=list)

    def get_class(self, name: str) -> ClassSymbol | None:
        """Find a top-level class inside this module."""
        for cls in self.classes:
            if cls.name == name:
                return cls
        return None

    def get_function(self, name: str) -> FunctionSymbol | None:
        """Find the implementation (non-overload preferred) of a module function."""
        fallback: FunctionSymbol | None = None
        for func in self.functions:
            if func.name == name:
                if not func.is_overload:
                    return func
                fallback = fallback or func
        return fallback


class SubsystemEdge(BaseModel):
    """Directed dependency edge between two Click subsystems."""

    model_config = ConfigDict(frozen=True)

    source_subsystem: str
    target_subsystem: str
    module_edges: list[str] = Field(default_factory=list)


class SubsystemSummary(BaseModel):
    """Logical subsystem grouping with module and dependency boundaries."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    modules: list[str] = Field(default_factory=list)
    exported_symbols: list[str] = Field(default_factory=list)
    internal_dependencies: list[str] = Field(default_factory=list)
    internal_dependents: list[str] = Field(default_factory=list)


class ChangesReleaseEntry(BaseModel):
    """Parsed changelog section from CHANGES.md at the pinned commit."""

    model_config = ConfigDict(frozen=True)

    version: str
    release_date: str | None = None
    bullets: list[str] = Field(default_factory=list)


class PyprojectSummary(BaseModel):
    """Build and test policy extracted from Click's pyproject.toml."""

    model_config = ConfigDict(frozen=True)

    name: str
    version: str
    requires_python: str
    build_backend: str
    dependencies: list[str] = Field(default_factory=list)
    pytest_testpaths: list[str] = Field(default_factory=list)
    pytest_filterwarnings: list[str] = Field(default_factory=list)
    pytest_addopts: str | None = None
    mypy_strict: bool = False
    ruff_select: list[str] = Field(default_factory=list)


class UpstreamInvariants(BaseModel):
    """Contractual invariants enforced by Click's upstream test suite."""

    model_config = ConfigDict(frozen=True)

    allowed_top_level_imports: list[str] = Field(default_factory=list)
    win_allowed_top_level_imports: list[str] = Field(default_factory=list)
    root_reexports: dict[str, str] = Field(default_factory=dict)
    deprecated_lazy_exports: list[str] = Field(default_factory=list)
    info_dict_targets: list[str] = Field(default_factory=list)


class TestFileSummary(BaseModel):
    """Static summary of a test file inside Click's tests/ tree."""

    __test__: ClassVar[bool] = False
    model_config = ConfigDict(frozen=True)

    relative_path: str
    category: Literal["pytest_unit", "pytest_submodule", "conftest", "typing_check"]
    target_subsystems: list[str] = Field(default_factory=list)
    imported_click_modules: list[str] = Field(default_factory=list)
    static_test_functions: list[str] = Field(default_factory=list)
    has_stress_marker: bool = False


class TestInventory(BaseModel):
    """Complete pytest structure and collected node IDs at base_commit."""

    __test__: ClassVar[bool] = False
    model_config = ConfigDict(frozen=True)

    total_files: int
    pytest_files: int
    typing_files: int
    test_files: list[TestFileSummary] = Field(default_factory=list)
    collected_total: int
    selected_default_count: int
    deselected_default_count: int
    selected_node_ids: list[str] = Field(default_factory=list)
    collection_command: str
    coverage_by_subsystem: dict[str, int] = Field(default_factory=dict)
    test_files_by_subsystem: dict[str, list[str]] = Field(default_factory=dict)


class RepoProfile(BaseModel):
    """Complete deterministic snapshot of the pinned target repository."""

    model_config = ConfigDict(frozen=True)

    repo_url: str
    integrity: RepoIntegrityReport
    pyproject: PyprojectSummary
    modules: list[ModuleAnalysis] = Field(default_factory=list)
    subsystems: list[SubsystemSummary] = Field(default_factory=list)
    subsystem_edges: list[SubsystemEdge] = Field(default_factory=list)
    invariants: UpstreamInvariants
    changes_history: list[ChangesReleaseEntry] = Field(default_factory=list)
    recent_commits: list[GitCommitSummary] = Field(default_factory=list)
    tests: TestInventory

    def find_module(self, module_name: str) -> ModuleAnalysis | None:
        """Look up module analysis by dotted module name (e.g. 'click.core')."""
        for mod in self.modules:
            if mod.module_name == module_name:
                return mod
        return None

    def all_public_symbols(self) -> set[str]:
        """Return every public symbol name defined across Click modules and root exports."""
        symbols: set[str] = set(self.invariants.root_reexports.keys())
        for mod in self.modules:
            symbols.update(mod.public_symbols)
        return symbols

    def class_by_name(self, module_name: str, class_name: str) -> ClassSymbol | None:
        """Look up a ClassSymbol inside module_name."""
        mod = self.find_module(module_name)
        if mod is None:
            return None
        return mod.get_class(class_name)

    def parameter_exists(
        self, module_name: str, symbol_path: str, param_name: str
    ) -> bool:
        """Check whether param_name exists on a function or Class.method in module_name."""
        mod = self.find_module(module_name)
        if mod is None:
            return False
        if "." in symbol_path:
            class_name, method_name = symbol_path.split(".", 1)
            cls = mod.get_class(class_name)
            if cls is None:
                return False
            func = cls.get_method(method_name)
        else:
            func = mod.get_function(symbol_path)
        if func is None:
            return False
        return any(p.name == param_name for p in func.parameters)
