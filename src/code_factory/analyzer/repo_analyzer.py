"""Deterministic Python AST analyzer for pallets/click source modules."""

from __future__ import annotations

import ast
import re
import tomllib
from collections import defaultdict
from pathlib import Path

from code_factory.analyzer.models import (
    ChangesReleaseEntry,
    ClassSymbol,
    FunctionSymbol,
    ImportRecord,
    ModuleAnalysis,
    ParameterSpec,
    PyprojectSummary,
    RepoProfile,
    SubsystemEdge,
    SubsystemSummary,
    TestInventory,
    UpstreamInvariants,
)
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.git_ops import (
    read_git_log_at_or_before_head,
    verify_repository_integrity,
)

SUBSYSTEM_MAP: dict[str, tuple[str, str]] = {
    "click.__init__": (
        "public_api_root",
        "Top-level public exports and deprecated lazy attribute dispatch.",
    ),
    "click.core": (
        "core_runtime",
        "Core Context, Command, Group, CommandCollection, Parameter, Option, and Argument runtime.",
    ),
    "click.globals": (
        "core_runtime",
        "Thread-local Context stack and color-default resolution.",
    ),
    "click.decorators": (
        "decorators",
        "Declarative CLI builder decorators (@command, @group, @option, @argument, etc.).",
    ),
    "click.types": (
        "parameter_types",
        "ParamType hierarchy and built-in validators/converters (Choice, Path, IntRange, etc.).",
    ),
    "click.parser": (
        "parser",
        "Low-level option/argument tokenization and parsing state machine.",
    ),
    "click.formatting": (
        "formatting",
        "HelpFormatter, definition-list layout, and ANSI-aware text wrapping.",
    ),
    "click._textwrap": (
        "formatting",
        "Visible-width-aware textwrapper internals supporting HelpFormatter.",
    ),
    "click.exceptions": (
        "exceptions",
        "Structured CLI error hierarchy, hints, fuzzy suggestions, and control-flow signals.",
    ),
    "click.shell_completion": (
        "shell_completion",
        "ShellComplete backends, script templates, and runtime completion resolution.",
    ),
    "click.termui": (
        "terminal_ui",
        "Interactive prompts, confirmations, styling, progress bars, editors, and paging.",
    ),
    "click._termui_impl": (
        "terminal_ui",
        "ProgressBar, Editor, URL launch, and pager backend implementations.",
    ),
    "click._winconsole": (
        "terminal_ui",
        "Windows console stream wrappers and Unicode I/O support.",
    ),
    "click.testing": (
        "testing_harness",
        "CliRunner test isolation, sys/fd stream capture, and Result inspection.",
    ),
    "click.utils": (
        "utilities_compat",
        "echo, open_file, LazyFile, app directories, and Windows arg expansion.",
    ),
    "click._compat": (
        "utilities_compat",
        "Stream wrappers, atomic writes, encoding detection, and ANSI stripping.",
    ),
    "click._utils": (
        "utilities_compat",
        "Internal UNSET/FLAG_NEEDS_VALUE sentinels shared across parser and core.",
    ),
}


def classify_module_subsystem(module_name: str) -> str:
    """Return canonical Click subsystem identifier for dotted module_name."""
    if module_name in SUBSYSTEM_MAP:
        return SUBSYSTEM_MAP[module_name][0]
    return "internal"


def _resolve_import_target(
    current_module: str, raw_module: str | None, level: int
) -> str:
    """Resolve relative Python imports inside `click` to canonical dotted module names."""
    if level == 0:
        return raw_module or ""
    parts = current_module.split(".")
    # Click has flat package `click.<mod>`; `__init__` is at package level.
    pkg_parts = parts if current_module.endswith(".__init__") else parts[:-1]
    if current_module == "click.__init__":
        pkg_parts = ["click"]
    up = max(level - 1, 0)
    if up > 0 and up < len(pkg_parts):
        base_parts = pkg_parts[:-up]
    elif up >= len(pkg_parts):
        base_parts = []
    else:
        base_parts = pkg_parts
    if raw_module:
        return ".".join([*base_parts, raw_module])
    return ".".join(base_parts)


def _is_type_checking_guard(test: ast.expr) -> bool:
    """Detect `if TYPE_CHECKING:` or `if t.TYPE_CHECKING:` guards."""
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _extract_imports_from_stmt(
    stmt: ast.stmt,
    current_module: str,
    scope: str,
    out: list[ImportRecord],
) -> None:
    if isinstance(stmt, ast.Import):
        for alias in stmt.names:
            out.append(
                ImportRecord(
                    module=alias.name,
                    names=[alias.name],
                    alias=alias.asname,
                    is_from=False,
                    level=0,
                    line=stmt.lineno,
                    scope=scope,  # type: ignore[arg-type]
                )
            )
    elif isinstance(stmt, ast.ImportFrom):
        resolved = _resolve_import_target(current_module, stmt.module, stmt.level)
        out.append(
            ImportRecord(
                module=resolved,
                names=[alias.name for alias in stmt.names],
                alias=None,
                is_from=True,
                level=stmt.level,
                line=stmt.lineno,
                scope=scope,  # type: ignore[arg-type]
            )
        )


def _collect_imports(
    stmts: list[ast.stmt],
    current_module: str,
    scope: str,
    out: list[ImportRecord],
) -> None:
    """Recursively gather imports while classifying top-level, TYPE_CHECKING, and deferred."""
    for stmt in stmts:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            _extract_imports_from_stmt(stmt, current_module, scope, out)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _collect_imports(stmt.body, current_module, "deferred", out)
        elif isinstance(stmt, ast.ClassDef):
            _collect_imports(stmt.body, current_module, scope, out)
        elif isinstance(stmt, ast.If):
            branch_scope = (
                "type_checking"
                if _is_type_checking_guard(stmt.test) and scope == "top_level"
                else scope
            )
            _collect_imports(stmt.body, current_module, branch_scope, out)
            _collect_imports(stmt.orelse, current_module, scope, out)
        elif isinstance(stmt, ast.Try):
            _collect_imports(stmt.body, current_module, scope, out)
            for handler in stmt.handlers:
                _collect_imports(handler.body, current_module, scope, out)
            _collect_imports(stmt.orelse, current_module, scope, out)
            _collect_imports(stmt.finalbody, current_module, scope, out)
        elif isinstance(stmt, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)):
            _collect_imports(stmt.body, current_module, scope, out)
            orelse = getattr(stmt, "orelse", [])
            if orelse:
                _collect_imports(orelse, current_module, scope, out)


def _safe_unparse(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    return ast.unparse(node)


def _extract_parameters(args: ast.arguments) -> list[ParameterSpec]:
    """Convert an AST arguments node into structured ParameterSpec entries."""
    params: list[ParameterSpec] = []

    posonly_count = len(args.posonlyargs)
    all_pos = [*args.posonlyargs, *args.args]
    pos_defaults: list[ast.expr | None] = [None] * (
        len(all_pos) - len(args.defaults)
    ) + list(args.defaults)

    for idx, (arg, default) in enumerate(zip(all_pos, pos_defaults, strict=True)):
        kind: str = "positional_only" if idx < posonly_count else "positional_or_keyword"
        params.append(
            ParameterSpec(
                name=arg.arg,
                kind=kind,  # type: ignore[arg-type]
                annotation=_safe_unparse(arg.annotation),
                default=_safe_unparse(default),
            )
        )

    if args.vararg is not None:
        params.append(
            ParameterSpec(
                name=args.vararg.arg,
                kind="var_positional",
                annotation=_safe_unparse(args.vararg.annotation),
            )
        )

    for kwarg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        params.append(
            ParameterSpec(
                name=kwarg.arg,
                kind="keyword_only",
                annotation=_safe_unparse(kwarg.annotation),
                default=_safe_unparse(default),
            )
        )

    if args.kwarg is not None:
        params.append(
            ParameterSpec(
                name=args.kwarg.arg,
                kind="var_keyword",
                annotation=_safe_unparse(args.kwarg.annotation),
            )
        )

    return params


def _extract_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef, parent_qualname: str | None = None
) -> FunctionSymbol:
    decorators = [ast.unparse(dec) for dec in node.decorator_list]
    is_overload = any(
        d == "overload" or d.endswith(".overload") for d in decorators
    )
    is_property = "property" in decorators or any(
        d.endswith(".setter") or d.endswith(".deleter") for d in decorators
    )
    qualname = f"{parent_qualname}.{node.name}" if parent_qualname else node.name
    return FunctionSymbol(
        name=node.name,
        qualname=qualname,
        line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        is_async=isinstance(node, ast.AsyncFunctionDef),
        is_public=not node.name.startswith("_"),
        is_property=is_property,
        is_overload=is_overload,
        decorators=decorators,
        parameters=_extract_parameters(node.args),
        return_annotation=_safe_unparse(node.returns),
        docstring=ast.get_docstring(node, clean=True),
    )


def _extract_class(node: ast.ClassDef) -> ClassSymbol:
    class_attributes: list[str] = []
    methods: list[FunctionSymbol] = []
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods.append(_extract_function(child, parent_qualname=node.name))
        elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
            class_attributes.append(child.target.id)
        elif isinstance(child, ast.Assign):
            for target in child.targets:
                if isinstance(target, ast.Name):
                    class_attributes.append(target.id)
    return ClassSymbol(
        name=node.name,
        line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        bases=[ast.unparse(base) for base in node.bases],
        is_public=not node.name.startswith("_"),
        decorators=[ast.unparse(dec) for dec in node.decorator_list],
        class_attributes=sorted(dict.fromkeys(class_attributes)),
        methods=methods,
        docstring=ast.get_docstring(node, clean=True),
    )


def _extract_public_constants(tree: ast.Module) -> tuple[list[str], list[str] | None]:
    constants: list[str] = []
    explicit_all: list[str] | None = None
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    if target.id == "__all__" and isinstance(
                        stmt.value, (ast.List, ast.Tuple)
                    ):
                        explicit_all = [
                            elt.value
                            for elt in stmt.value.elts
                            if isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                        ]
                    elif not target.id.startswith("_"):
                        constants.append(target.id)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if not stmt.target.id.startswith("_"):
                constants.append(stmt.target.id)
    return sorted(dict.fromkeys(constants)), explicit_all


def _parse_module(file_path: Path, repo_root: Path) -> ModuleAnalysis:
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    rel_path = file_path.relative_to(repo_root).as_posix()
    stem = file_path.stem
    module_name = f"click.{stem}"
    subsystem = classify_module_subsystem(module_name)

    imports: list[ImportRecord] = []
    _collect_imports(tree.body, module_name, "top_level", imports)

    internal_deps: set[str] = set()
    top_external: set[str] = set()
    deferred_external: set[str] = set()

    for rec in imports:
        if rec.module == "click" or rec.module.startswith("click."):
            target_mod = rec.module
            if target_mod == "click" and rec.is_from:
                for imported_name in rec.names:
                    candidate = f"click.{imported_name}"
                    if (repo_root / "src" / "click" / f"{imported_name}.py").is_file():
                        internal_deps.add(candidate)
            elif target_mod != module_name:
                internal_deps.add(target_mod)
        elif rec.scope == "top_level" and rec.module:
            top_external.add(rec.module.split(".")[0])
        elif rec.scope == "deferred" and rec.module:
            deferred_external.add(rec.module.split(".")[0])

    classes = [_extract_class(n) for n in tree.body if isinstance(n, ast.ClassDef)]
    functions = [
        _extract_function(n)
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    constants, explicit_all = _extract_public_constants(tree)

    if explicit_all is not None:
        public_symbols = sorted(dict.fromkeys(explicit_all))
    else:
        raw_pub = (
            [c.name for c in classes if c.is_public]
            + [f.name for f in functions if f.is_public]
            + constants
        )
        # Keep root re-exports when analyzing __init__.py.
        if stem == "__init__":
            for rec in imports:
                if rec.is_from and rec.scope == "top_level" and rec.module.startswith("click."):
                    raw_pub.extend(
                        name for name in rec.names if not name.startswith("_")
                    )
        public_symbols = sorted(dict.fromkeys(raw_pub))

    return ModuleAnalysis(
        module_name=module_name,
        relative_path=rel_path,
        subsystem=subsystem,
        line_count=len(source.splitlines()),
        module_docstring=ast.get_docstring(tree, clean=True),
        imports=imports,
        internal_dependencies=sorted(internal_deps),
        external_stdlib_imports_top_level=sorted(top_external),
        external_stdlib_imports_deferred=sorted(deferred_external),
        public_constants=constants,
        classes=classes,
        functions=functions,
        public_symbols=public_symbols,
    )


def _parse_pyproject(repo_root: Path) -> PyprojectSummary:
    pyproject_path = repo_root / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = data.get("project", {})
    build_sys = data.get("build-system", {})
    tool = data.get("tool", {})
    pytest_opts = tool.get("pytest", {}).get("ini_options", {})
    mypy_opts = tool.get("mypy", {})
    ruff_lint = tool.get("ruff", {}).get("lint", {})
    return PyprojectSummary(
        name=str(project.get("name", "")),
        version=str(project.get("version", "")),
        requires_python=str(project.get("requires-python", "")),
        build_backend=str(build_sys.get("build-backend", "")),
        dependencies=list(project.get("dependencies", [])),
        pytest_testpaths=list(pytest_opts.get("testpaths", [])),
        pytest_filterwarnings=list(pytest_opts.get("filterwarnings", [])),
        pytest_addopts=pytest_opts.get("addopts"),
        mypy_strict=bool(mypy_opts.get("strict", False)),
        ruff_select=list(ruff_lint.get("select", [])),
    )


def _parse_invariants(
    repo_root: Path, init_module: ModuleAnalysis | None
) -> UpstreamInvariants:
    allowed_imports: list[str] = []
    win_allowed_imports: list[str] = []
    import_test_path = repo_root / "tests" / "test_imports.py"
    if import_test_path.is_file():
        tree = ast.parse(import_test_path.read_text(encoding="utf-8"))
        for stmt in tree.body:
            if (
                isinstance(stmt, ast.Assign)
                and any(
                    isinstance(t, ast.Name) and t.id == "ALLOWED_IMPORTS"
                    for t in stmt.targets
                )
                and isinstance(stmt.value, ast.Set)
            ):
                allowed_imports = sorted(
                    elt.value
                    for elt in stmt.value.elts
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                )
            elif (
                isinstance(stmt, ast.If)
                and isinstance(stmt.test, ast.Name)
                and stmt.test.id == "WIN"
            ):
                for sub in stmt.body:
                    if (
                        isinstance(sub, ast.Expr)
                        and isinstance(sub.value, ast.Call)
                        and isinstance(sub.value.func, ast.Attribute)
                        and sub.value.func.attr == "update"
                        and sub.value.args
                        and isinstance(sub.value.args[0], ast.Set)
                    ):
                        win_allowed_imports = sorted(
                            elt.value
                            for elt in sub.value.args[0].elts
                            if isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                        )

    root_reexports: dict[str, str] = {}
    if init_module is not None:
        for rec in init_module.imports:
            if rec.is_from and rec.scope == "top_level" and rec.module.startswith("click."):
                for symbol in rec.names:
                    if not symbol.startswith("_"):
                        root_reexports[symbol] = f"{rec.module}.{symbol}"

    deprecated_lazy_exports: list[str] = []
    init_file = repo_root / "src" / "click" / "__init__.py"
    if init_file.is_file():
        init_tree = ast.parse(init_file.read_text(encoding="utf-8"))
        for stmt in init_tree.body:
            if isinstance(stmt, ast.FunctionDef) and stmt.name == "__getattr__":
                for node in ast.walk(stmt):
                    if (
                        isinstance(node, ast.Compare)
                        and isinstance(node.left, ast.Name)
                        and node.left.id == "name"
                        and node.comparators
                        and isinstance(node.comparators[0], ast.Constant)
                        and isinstance(node.comparators[0].value, str)
                    ):
                        deprecated_lazy_exports.append(node.comparators[0].value)

    info_dict_targets: list[str] = []
    info_test_path = repo_root / "tests" / "test_info_dict.py"
    if info_test_path.is_file():
        text = info_test_path.read_text(encoding="utf-8")
        targets = re.findall(r"click\.(?:types\.)?([A-Za-z_][A-Za-z0-9_]*)", text)
        info_dict_targets = sorted(dict.fromkeys(targets))

    return UpstreamInvariants(
        allowed_top_level_imports=allowed_imports,
        win_allowed_top_level_imports=win_allowed_imports,
        root_reexports=dict(sorted(root_reexports.items())),
        deprecated_lazy_exports=sorted(dict.fromkeys(deprecated_lazy_exports)),
        info_dict_targets=info_dict_targets,
    )


def _parse_changes(repo_root: Path) -> list[ChangesReleaseEntry]:
    changes_path = repo_root / "CHANGES.md"
    if not changes_path.is_file():
        return []
    entries: list[ChangesReleaseEntry] = []
    current_version: str | None = None
    current_date: str | None = None
    bullets: list[str] = []
    current_bullet: list[str] = []

    def _flush_bullet() -> None:
        if current_bullet:
            bullets.append(" ".join(" ".join(current_bullet).split()))
            current_bullet.clear()

    def _flush_version() -> None:
        _flush_bullet()
        if current_version is not None:
            entries.append(
                ChangesReleaseEntry(
                    version=current_version,
                    release_date=current_date,
                    bullets=list(bullets),
                )
            )
            bullets.clear()

    version_re = re.compile(r"^##\s+Version\s+([^\s]+)")
    released_re = re.compile(r"^Released\s+(.+)$")

    for line in changes_path.read_text(encoding="utf-8").splitlines():
        m_ver = version_re.match(line.strip())
        if m_ver:
            _flush_version()
            current_version = m_ver.group(1)
            current_date = None
            continue
        if current_version is None:
            continue
        stripped = line.strip()
        m_rel = released_re.match(stripped)
        if m_rel and current_date is None:
            current_date = m_rel.group(1).strip()
            continue
        if line.startswith("- "):
            _flush_bullet()
            current_bullet.append(line[2:].strip())
        elif current_bullet and stripped:
            current_bullet.append(stripped)
        elif not stripped:
            _flush_bullet()

    _flush_version()
    return entries


def _build_subsystems(
    modules: list[ModuleAnalysis], invariants: UpstreamInvariants
) -> tuple[list[SubsystemSummary], list[SubsystemEdge]]:
    grouped: dict[str, list[ModuleAnalysis]] = defaultdict(list)
    mod_to_sub: dict[str, str] = {}
    for mod in modules:
        grouped[mod.subsystem].append(mod)
        mod_to_sub[mod.module_name] = mod.subsystem

    deps_map: dict[str, set[str]] = defaultdict(set)
    rev_deps_map: dict[str, set[str]] = defaultdict(set)
    edge_pairs: dict[tuple[str, str], set[str]] = defaultdict(set)

    for mod in modules:
        src_sub = mod.subsystem
        for dep_mod in mod.internal_dependencies:
            tgt_sub = mod_to_sub.get(dep_mod, classify_module_subsystem(dep_mod))
            if tgt_sub != src_sub:
                deps_map[src_sub].add(tgt_sub)
                rev_deps_map[tgt_sub].add(src_sub)
                edge_pairs[(src_sub, tgt_sub)].add(f"{mod.module_name} -> {dep_mod}")

    desc_lookup = {sub: desc for sub, desc in SUBSYSTEM_MAP.values()}
    root_exports_by_mod: dict[str, list[str]] = defaultdict(list)
    for sym, target in invariants.root_reexports.items():
        mod_name = target.rsplit(".", 1)[0]
        root_exports_by_mod[mod_name].append(sym)

    summaries: list[SubsystemSummary] = []
    for sub_name in sorted(grouped.keys()):
        sub_mods = sorted(grouped[sub_name], key=lambda m: m.module_name)
        exported: set[str] = set()
        for mod in sub_mods:
            exported.update(root_exports_by_mod.get(mod.module_name, ()))
            if not mod.module_name.split(".")[-1].startswith("_"):
                exported.update(mod.public_symbols)
        summaries.append(
            SubsystemSummary(
                name=sub_name,
                description=desc_lookup.get(
                    sub_name, f"Internal Click subsystem '{sub_name}'."
                ),
                modules=[m.module_name for m in sub_mods],
                exported_symbols=sorted(exported),
                internal_dependencies=sorted(deps_map.get(sub_name, set())),
                internal_dependents=sorted(rev_deps_map.get(sub_name, set())),
            )
        )

    edges = [
        SubsystemEdge(
            source_subsystem=src,
            target_subsystem=tgt,
            module_edges=sorted(mod_edges),
        )
        for (src, tgt), mod_edges in sorted(edge_pairs.items())
    ]
    return summaries, edges


def analyze_repository(
    paths: FactoryPaths,
    policy: TargetRepoPolicy,
    test_inventory: TestInventory,
    *,
    check_remote: bool = True,
    check_tag: bool = True,
) -> RepoProfile:
    """Verify integrity of Click at base_commit and return full AST-derived RepoProfile."""
    integrity = verify_repository_integrity(
        paths.repo_dir, policy, check_remote=check_remote, check_tag=check_tag
    )
    click_src_dir = paths.repo_dir / "src" / "click"
    if not click_src_dir.is_dir():
        raise FileNotFoundError(f"Expected Click package directory at {click_src_dir}")

    modules = [
        _parse_module(py_file, paths.repo_dir)
        for py_file in sorted(click_src_dir.glob("*.py"))
    ]
    init_module = next(
        (m for m in modules if m.module_name == "click.__init__"), None
    )
    pyproject = _parse_pyproject(paths.repo_dir)
    invariants = _parse_invariants(paths.repo_dir, init_module)
    subsystems, edges = _build_subsystems(modules, invariants)
    changes = _parse_changes(paths.repo_dir)
    commits = read_git_log_at_or_before_head(paths.repo_dir, max_count=30)

    return RepoProfile(
        repo_url=policy.repo_url,
        integrity=integrity,
        pyproject=pyproject,
        modules=modules,
        subsystems=subsystems,
        subsystem_edges=edges,
        invariants=invariants,
        changes_history=changes,
        recent_commits=commits,
        tests=test_inventory,
    )
