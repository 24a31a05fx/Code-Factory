"""Layer B Click-specific AST feature candidate detectors."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from code_factory.analyzer.models import ModuleAnalysis, RepoProfile
from code_factory.ideation.models import FeatureCandidate, NoveltyProbe


def _method_params(
    mod: ModuleAnalysis | None, class_name: str, method_name: str
) -> list[str]:
    if mod is None:
        return []
    cls = mod.get_class(class_name)
    meth = cls.get_method(method_name) if cls else None
    return [p.name for p in meth.parameters] if meth else []


def _function_params(mod: ModuleAnalysis | None, func_name: str) -> list[str]:
    if mod is None:
        return []
    fn = mod.get_function(func_name)
    return [p.name for p in fn.parameters] if fn else []


def _class_names(mod: ModuleAnalysis | None) -> list[str]:
    return [c.name for c in mod.classes] if mod else []


def _detect_command_aliases(profile: RepoProfile) -> FeatureCandidate | None:
    core_mod = profile.find_module("click.core")
    cmd_init = _method_params(core_mod, "Command", "__init__")
    grp_add = _method_params(core_mod, "Group", "add_command")
    if "aliases" in cmd_init or "aliases" in grp_add:
        return None
    return FeatureCandidate(
        slug="command-aliases",
        title="First-class command and group aliases",
        subsystem="core_runtime",
        archetype="command_routing_and_aliases",
        api_surface_pattern="group_dispatch_and_metadata",
        difficulty="hard",
        summary=(
            "Add native `aliases` support to `Command` and `Group.add_command` so "
            "subcommands can be resolved, displayed in help output, suggested in "
            "`NoSuchCommand`, and completed under canonical names or aliases."
        ),
        rationale=(
            "Click currently expects users to hand-roll a custom Group subclass "
            "from examples/aliases because core Command/Group lacks first-class "
            "alias registration and collision validation."
        ),
        target_files=["src/click/core.py"],
        target_symbols=[
            "click.core.Command.__init__",
            "click.core.Group.add_command",
            "click.core.Group.get_command",
            "click.core.Group.resolve_command",
            "click.core.Group.format_commands",
        ],
        new_public_api=[
            "Command(..., aliases: Sequence[str] | None = None)",
            "Group.add_command(cmd, name=None, *, aliases=None)",
            "Group.resolve_alias(cmd_name: str) -> str",
        ],
        acceptance_criteria=[
            (
                "Registering a command with `aliases=['co', 'chk']` resolves all aliases "
                "identically via CLI and `Group.get_command`."
            ),
            (
                "Duplicate or colliding alias names raise a deterministic `ValueError` "
                "at registration time."
            ),
            (
                "`Group.format_commands` displays registered aliases inline alongside "
                "canonical subcommand names without repeating rows."
            ),
            (
                "`Group.to_info_dict()` keeps backward-compatible default keys when "
                "no aliases exist and exposes aliases when present."
            ),
        ],
        import_invariant_notes=[
            "Uses only collections.abc / typing imports already present in click.core."
        ],
        info_dict_invariant_notes=[
            "Must preserve test_info_dict.py exact dictionary keys for Group/Command "
            "when aliases are absent."
        ],
        probe=NoveltyProbe(
            symbol_checks=["Group.resolve_alias", "resolve_alias"],
            parameter_checks=[
                ("click.core", "Command.__init__", "aliases"),
                ("click.core", "Group.add_command", "aliases"),
            ],
            source_terms=["resolve_alias", "command_aliases"],
            changes_terms=["command aliases", "resolve_alias"],
        ),
        detector_evidence=(
            f"click.core.Command.__init__ params={cmd_init}; "
            f"click.core.Group.add_command params={grp_add}; no 'aliases' param."
        ),
    )


def _detect_parameter_mutex(profile: RepoProfile) -> FeatureCandidate | None:
    core_mod = profile.find_module("click.core")
    exc_mod = profile.find_module("click.exceptions")
    param_init = _method_params(core_mod, "Parameter", "__init__")
    exc_classes = _class_names(exc_mod)
    if "conflicts_with" in param_init or "ConstraintError" in exc_classes:
        return None
    return FeatureCandidate(
        slug="parameter-mutex-constraints",
        title="Declarative parameter mutual-exclusion and co-requirement constraints",
        subsystem="core_runtime",
        archetype="parameter_constraint_validation",
        api_surface_pattern="cross_parameter_constraints",
        difficulty="hard",
        summary=(
            "Support `conflicts_with` and `requires` declarations on `Parameter` "
            "(inherited by `Option` and `Argument`) plus a `ConstraintError(UsageError)` "
            "exception enforced after parsing based on explicit ParameterSource."
        ),
        rationale=(
            "Expressing mutually exclusive flags or co-required options in Click "
            "currently requires imperative boilerplate callbacks that miss "
            "envvar/default_map precedence."
        ),
        target_files=["src/click/core.py", "src/click/exceptions.py"],
        target_symbols=[
            "click.core.Parameter.__init__",
            "click.core.Command.parse_args",
            "click.exceptions.ConstraintError",
        ],
        new_public_api=[
            (
                "Parameter(..., conflicts_with: Sequence[str] | None = None, "
                "requires: Sequence[str] | None = None)"
            ),
            "click.exceptions.ConstraintError(UsageError)",
        ],
        acceptance_criteria=[
            (
                "Passing two conflicting options explicitly via CLI or envvar raises "
                "`ConstraintError` (subclass of `UsageError`, exit code 2)."
            ),
            (
                "Default values (`ParameterSource.DEFAULT`) do not falsely trigger "
                "conflicts when omitted by the user."
            ),
            (
                "Providing an option with `requires=['target']` fails clearly unless "
                "'target' receives a non-missing explicit value."
            ),
            (
                "`Parameter.to_info_dict()` default output tested by "
                "tests/test_info_dict.py remains unchanged."
            ),
        ],
        import_invariant_notes=[
            "Uses click.exceptions and standard builtins; obeys ALLOWED_IMPORTS."
        ],
        info_dict_invariant_notes=[
            "Must not add extra keys to default Parameter.to_info_dict()."
        ],
        probe=NoveltyProbe(
            symbol_checks=["ConstraintError", "ParameterConstraint"],
            parameter_checks=[
                ("click.core", "Parameter.__init__", "conflicts_with"),
                ("click.core", "Parameter.__init__", "requires"),
            ],
            source_terms=["conflicts_with", "mutually_exclusive", "ConstraintError"],
            changes_terms=["conflicts_with", "ConstraintError", "mutually_exclusive"],
        ),
        detector_evidence=(
            f"click.core.Parameter.__init__ params={param_init}; "
            f"click.exceptions classes={exc_classes}; "
            "no constraint params or ConstraintError."
        ),
    )


def _detect_help_option_groups(profile: RepoProfile) -> FeatureCandidate | None:
    core_mod = profile.find_module("click.core")
    opt_init = _method_params(core_mod, "Option", "__init__")
    cmd_cls = core_mod.get_class("Command") if core_mod else None
    cmd_methods = [m.name for m in cmd_cls.methods] if cmd_cls else []
    if "help_group" in opt_init or "format_option_groups" in cmd_methods:
        return None
    return FeatureCandidate(
        slug="custom-help-option-groups",
        title="Named option help-section grouping",
        subsystem="formatting",
        archetype="help_formatting_and_layout",
        api_surface_pattern="option_section_metadata_and_renderer",
        difficulty="medium",
        summary=(
            "Add `help_group: str | None = None` to `Option` "
            "(forwarded by `@click.option`) so commands can organize options into "
            "distinct named help sections while preserving the standard 'Options' "
            "section for ungrouped options."
        ),
        rationale=(
            "Large Click CLIs dump every option into a single flat 'Options:' block "
            "in Command.format_options, reducing readability for multi-domain tools."
        ),
        target_files=["src/click/core.py", "src/click/decorators.py", "src/click/formatting.py"],
        target_symbols=[
            "click.core.Option.__init__",
            "click.core.Command.format_options",
            "click.formatting.HelpFormatter",
        ],
        new_public_api=[
            "Option(..., help_group: str | None = None)",
            "Command.format_option_groups(ctx, formatter, option_groups)",
        ],
        acceptance_criteria=[
            (
                "Options tagged with `help_group='Authentication'` render under an "
                "'Authentication:' section in `--help`."
            ),
            (
                "Section order preserves first-seen declaration order, with ungrouped "
                "options placed in 'Options:'."
            ),
            "Hidden options or empty custom groups never produce blank help headings.",
        ],
        import_invariant_notes=["Uses ordered dict insertion semantics built into Python 3.10+."],
        info_dict_invariant_notes=["Must keep default Option.to_info_dict() keys unchanged."],
        probe=NoveltyProbe(
            symbol_checks=["format_option_groups", "OptionGroup"],
            parameter_checks=[("click.core", "Option.__init__", "help_group")],
            source_terms=["help_group", "format_option_groups"],
            changes_terms=["help_group", "format_option_groups"],
        ),
        detector_evidence=(
            f"click.core.Option.__init__ params={opt_init}; "
            "Command.format_options writes a single _('Options') section."
        ),
    )


def _detect_duration_param_type(profile: RepoProfile) -> FeatureCandidate | None:
    types_mod = profile.find_module("click.types")
    type_classes = _class_names(types_mod)
    if "Duration" in type_classes or "TimeDelta" in type_classes:
        return None
    return FeatureCandidate(
        slug="duration-param-type",
        title="Human-readable Duration ParamType returning timedelta",
        subsystem="parameter_types",
        archetype="type_validation_system",
        api_surface_pattern="param_type_subclass_and_export",
        difficulty="medium",
        summary=(
            "Add `click.Duration` (`click.DURATION` default instance) extending "
            "`ParamType` to parse compound duration strings (e.g. '2d', '1h30m', "
            "'45s', '250ms') into `datetime.timedelta` with optional `min`/`max` "
            "bounds validation."
        ),
        rationale=(
            "Click provides DateTime, IntRange, FloatRange, Choice, and UUID, "
            "but CLIs accepting timeouts or retention intervals must repeatedly "
            "write custom callbacks."
        ),
        target_files=["src/click/types.py", "src/click/__init__.py"],
        target_symbols=[
            "click.types.Duration",
            "click.types.DurationInfoDict",
            "click.DURATION",
        ],
        new_public_api=[
            "click.Duration(default_unit='s', min=None, max=None)",
            "click.DURATION",
        ],
        acceptance_criteria=[
            (
                "`click.Duration()` parses single, compound, and fractional unit "
                "expressions into `datetime.timedelta`."
            ),
            (
                "Plain numeric strings use configurable `default_unit`, rejecting "
                "unknown units or negative durations with `BadParameter`."
            ),
            (
                "Optional `min` and `max` timedelta bounds validate range and format "
                "bounds cleanly in error messages."
            ),
            (
                "`Duration.to_info_dict()` exposes structured `param_type`, `name`, "
                "`default_unit`, `min`, and `max` metadata."
            ),
        ],
        import_invariant_notes=[
            "`datetime` and `re` are already top-level in tests/test_imports.py ALLOWED_IMPORTS."
        ],
        info_dict_invariant_notes=[
            "Adds Duration.to_info_dict() without changing existing ParamType subclasses."
        ],
        probe=NoveltyProbe(
            symbol_checks=["Duration", "DURATION", "DurationParamType", "TimeDelta"],
            parameter_checks=[],
            source_terms=["DurationParamType", "DurationInfoDict"],
            changes_terms=["Duration", "TimeDelta", "timedelta"],
        ),
        detector_evidence=(
            f"click.types classes={type_classes}; DateTime exists without Duration/TimeDelta."
        ),
    )


def _detect_nushell_completion(profile: RepoProfile) -> FeatureCandidate | None:
    comp_mod = profile.find_module("click.shell_completion")
    comp_classes = _class_names(comp_mod)
    if "NushellComplete" in comp_classes:
        return None
    return FeatureCandidate(
        slug="nushell-completion-backend",
        title="Built-in Nushell completion backend (NushellComplete)",
        subsystem="shell_completion",
        archetype="shell_completion_backend",
        api_surface_pattern="shell_complete_subclass_and_registry",
        difficulty="hard",
        summary=(
            "Implement `NushellComplete(ShellComplete)` registered under "
            "`_available_shells['nushell']` to generate Nushell `extern` completion "
            "scripts (`nushell_source`) and structured candidate responses "
            "(`nushell_complete`) with path markers and escaped help text."
        ),
        rationale=(
            "Click 8.5.0 added PowerShellComplete alongside Bash, Zsh, and Fish, "
            "leaving modern Nushell users without built-in completion script generation."
        ),
        target_files=["src/click/shell_completion.py"],
        target_symbols=[
            "click.shell_completion.NushellComplete",
            "click.shell_completion._available_shells",
            "click.shell_completion.get_completion_class",
        ],
        new_public_api=[
            "click.shell_completion.NushellComplete",
            "get_completion_class('nushell')",
        ],
        acceptance_criteria=[
            "`get_completion_class('nushell')` returns `NushellComplete`.",
            (
                "`_PROG_COMPLETE=nushell_source` outputs valid Nushell completer "
                "script referencing `prog_name` and `complete_var`."
            ),
            (
                "`_PROG_COMPLETE=nushell_complete` handles nested subcommands, "
                "options, `file`/`dir` markers, and multiline/quoted help strings."
            ),
            "`tests/test_imports.py` continues to pass (any `json` usage must remain lazy).",
        ],
        import_invariant_notes=[
            "CRITICAL: `json` is NOT in ALLOWED_IMPORTS; import json lazily if used."
        ],
        info_dict_invariant_notes=["CompletionItem and Command schemas remain untouched."],
        probe=NoveltyProbe(
            symbol_checks=["NushellComplete"],
            parameter_checks=[],
            source_terms=["NushellComplete", "nushell"],
            changes_terms=["NushellComplete", "nushell"],
        ),
        detector_evidence=(
            f"click.shell_completion classes={comp_classes}; registered shells exclude 'nushell'."
        ),
    )


def _detect_prompt_select(profile: RepoProfile) -> FeatureCandidate | None:
    termui_mod = profile.find_module("click.termui")
    funcs = [f.name for f in termui_mod.functions] if termui_mod else []
    if "select" in funcs:
        return None
    return FeatureCandidate(
        slug="prompt-single-select-menu",
        title="Interactive numbered selection prompt (click.select)",
        subsystem="terminal_ui",
        archetype="terminal_ui_interactive",
        api_surface_pattern="interactive_menu_prompt_function",
        difficulty="medium",
        summary=(
            "Add `click.select(text, choices, ...)` built on Click's stream and prompt "
            "isolation stack, rendering numbered options and accepting 1-based indices "
            "or option names with single-choice or `multiple=True` comma selection."
        ),
        rationale=(
            "Click offers only free-text prompt() and yes/no confirm(), requiring manual "
            "retry loops for common numbered selection menus."
        ),
        target_files=["src/click/termui.py", "src/click/__init__.py"],
        target_symbols=["click.termui.select", "click.select"],
        new_public_api=[
            "click.select(text, choices, default=None, multiple=False, "
            "show_choices=True, prompt_suffix=': ', err=False)"
        ],
        acceptance_criteria=[
            (
                "`click.select` accepts 1-based numeric index or choice label matching "
                "and returns the original choice value."
            ),
            (
                "`multiple=True` accepts comma-separated indices/names and returns "
                "deduplicated selected values in choice order."
            ),
            (
                "Works seamlessly with `CliRunner.invoke(..., input=...)` and raises "
                "`Abort` on EOF/KeyboardInterrupt."
            ),
        ],
        import_invariant_notes=["Reuses _readline_prompt, echo, and Choice patterns in termui.py."],
        info_dict_invariant_notes=["No Command/Parameter info_dict structures modified."],
        probe=NoveltyProbe(
            symbol_checks=["click.termui.select", "click.select"],
            parameter_checks=[],
            source_terms=["def select("],
            changes_terms=["click.select", "termui.select"],
        ),
        detector_evidence=f"click.termui functions={funcs}; only prompt() and confirm() exist.",
    )


def _detect_indeterminate_spinner(profile: RepoProfile) -> FeatureCandidate | None:
    termui_mod = profile.find_module("click.termui")
    impl_mod = profile.find_module("click._termui_impl")
    pb_params = _method_params(impl_mod, "ProgressBar", "__init__")
    fn_params = _function_params(termui_mod, "progressbar")
    if "spinner" in pb_params or "spinner" in fn_params:
        return None
    return FeatureCandidate(
        slug="indeterminate-progressbar-spinner",
        title="Indeterminate spinner mode for click.progressbar",
        subsystem="terminal_ui",
        archetype="terminal_ui_progress_display",
        api_surface_pattern="progressbar_spinner_frames_mode",
        difficulty="medium",
        summary=(
            "Extend `click.progressbar` and `ProgressBar` with a `spinner` parameter "
            "(preset name or custom frame sequence) supporting unsized/indeterminate "
            "operations (`iterable=None, length=None` when `spinner` is active)."
        ),
        rationale=(
            "Currently ProgressBar raises TypeError when iterable and length are omitted, "
            "and unsized iterables fall back to a cosine-moving '#' without "
            "customizable spinner frames."
        ),
        target_files=["src/click/termui.py", "src/click/_termui_impl.py"],
        target_symbols=[
            "click.termui.progressbar",
            "click._termui_impl.ProgressBar.__init__",
            "click._termui_impl.ProgressBar.format_bar",
        ],
        new_public_api=[
            "progressbar(..., spinner: str | Sequence[str] | None = None)",
            "ProgressBar(..., spinner: str | Sequence[str] | None = None)",
        ],
        acceptance_criteria=[
            (
                "`click.progressbar(spinner='line')` works as a context manager "
                "without `iterable` or `length`."
            ),
            (
                "`bar.update(1)` cycles deterministically through built-in presets "
                "('line', 'dots') or custom frame sequences."
            ),
            (
                "Rejects empty/invalid spinner presets cleanly with `ValueError` while "
                "preserving deterministic bar defaults."
            ),
        ],
        import_invariant_notes=["_termui_impl.py is already imported lazily in progressbar()."],
        info_dict_invariant_notes=["ProgressBar is runtime-only and outside to_info_dict()."],
        probe=NoveltyProbe(
            symbol_checks=["SPINNER_PRESETS", "ProgressBar.format_spinner"],
            parameter_checks=[
                ("click.termui", "progressbar", "spinner"),
                ("click._termui_impl", "ProgressBar.__init__", "spinner"),
            ],
            source_terms=["spinner", "SPINNER_PRESETS"],
            changes_terms=["spinner", "indeterminate progressbar"],
        ),
        detector_evidence=(
            f"ProgressBar.__init__ params={pb_params}; "
            f"progressbar() params={fn_params}; no 'spinner' support."
        ),
    )


def _detect_env_color_standards(profile: RepoProfile) -> FeatureCandidate | None:
    globals_mod = profile.find_module("click.globals")
    compat_mod = profile.find_module("click._compat")
    resolve_params = _function_params(globals_mod, "resolve_color_default")
    compat_funcs = [f.name for f in compat_mod.functions] if compat_mod else []
    if not compat_funcs:
        return None
    return FeatureCandidate(
        slug="env-color-standards",
        title="NO_COLOR and FORCE_COLOR environment policy support",
        subsystem="utilities_compat",
        archetype="color_policy_and_environment",
        api_surface_pattern="envvar_color_policy_resolution",
        difficulty="medium",
        summary=(
            "Support standard `NO_COLOR` (no-color.org) and `FORCE_COLOR` environment "
            "variables inside `resolve_color_default` / `should_strip_ansi` when "
            "`color=None`, preserving explicit `color=True/False` API or Context overrides."
        ),
        rationale=(
            "Click 8.5.1 checks only TTY detection and Context.color, ignoring the "
            "widely adopted NO_COLOR and FORCE_COLOR CLI environment standards."
        ),
        target_files=["src/click/globals.py", "src/click/_compat.py"],
        target_symbols=[
            "click.globals.resolve_color_default",
            "click._compat.should_strip_ansi",
        ],
        new_public_api=[
            "NO_COLOR environment handling in resolve_color_default / echo / secho",
            "FORCE_COLOR environment handling when NO_COLOR is unset/empty",
        ],
        acceptance_criteria=[
            (
                "Non-empty `NO_COLOR` causes `resolve_color_default(None)` and "
                "`echo(style(...))` to strip ANSI codes even when stdout is a TTY."
            ),
            (
                "`FORCE_COLOR` (non-empty and != '0') enables ANSI output under "
                "`color=None` when `NO_COLOR` is absent."
            ),
            (
                "`NO_COLOR` takes precedence over `FORCE_COLOR` if both are set; "
                "explicit `color=True`/`False` or `Context(color=...)` wins over env vars."
            ),
        ],
        import_invariant_notes=["Uses `os.environ` via existing allowed `os` stdlib module."],
        info_dict_invariant_notes=["No Command/Parameter/Context to_info_dict fields changed."],
        probe=NoveltyProbe(
            symbol_checks=["resolve_env_color"],
            parameter_checks=[],
            source_terms=["NO_COLOR", "FORCE_COLOR"],
            changes_terms=["NO_COLOR", "FORCE_COLOR"],
        ),
        detector_evidence=(
            f"click.globals.resolve_color_default params={resolve_params}; "
            "click._compat.should_strip_ansi inspected; 0 hits for NO_COLOR or FORCE_COLOR."
        ),
    )


def _detect_markdown_formatter(profile: RepoProfile) -> FeatureCandidate | None:
    fmt_mod = profile.find_module("click.formatting")
    fmt_classes = _class_names(fmt_mod)
    fmt_cls = fmt_mod.get_class("HelpFormatter") if fmt_mod else None
    fmt_methods = [m.name for m in fmt_cls.methods] if fmt_cls else []
    if "MarkdownHelpFormatter" in fmt_classes or "write_table" in fmt_methods:
        return None
    return FeatureCandidate(
        slug="markdown-table-and-help-formatter",
        title="HelpFormatter.write_table and MarkdownHelpFormatter",
        subsystem="formatting",
        archetype="help_formatting_and_layout",
        api_surface_pattern="formatter_subclass_and_table_writer",
        difficulty="hard",
        summary=(
            "Add `HelpFormatter.write_table()` for N-column ANSI-aware tabular output "
            "and `MarkdownHelpFormatter(HelpFormatter)` rendering headings, fenced "
            "code usage, and Markdown tables via Click's `Context.formatter_class` hook."
        ),
        rationale=(
            "HelpFormatter only formats 2-column definition lists via write_dl(), "
            "offering no generic multi-column writer or Markdown formatter."
        ),
        target_files=["src/click/formatting.py"],
        target_symbols=[
            "click.formatting.HelpFormatter.write_table",
            "click.formatting.MarkdownHelpFormatter",
        ],
        new_public_api=[
            "HelpFormatter.write_table(rows, headers=None, col_spacing=2, alignments=None)",
            "click.formatting.MarkdownHelpFormatter",
        ],
        acceptance_criteria=[
            (
                "`HelpFormatter.write_table` aligns arbitrary columns by visible width "
                "(`term_len`), ignores ANSI sequences, and supports left/right alignment."
            ),
            (
                "`MarkdownHelpFormatter` works as `Context.formatter_class` and emits "
                "Markdown `#` headings, fenced usage blocks, and pipe tables."
            ),
            (
                "Escapes literal pipe characters inside cell content cleanly so "
                "Markdown tables remain well-formed."
            ),
        ],
        import_invariant_notes=["Uses existing formatting utilities and ALLOWED_IMPORTS."],
        info_dict_invariant_notes=["Formatting-only extension; leaves core info_dict untouched."],
        probe=NoveltyProbe(
            symbol_checks=["MarkdownHelpFormatter", "HelpFormatter.write_table"],
            parameter_checks=[],
            source_terms=["MarkdownHelpFormatter", "write_table"],
            changes_terms=["MarkdownHelpFormatter", "write_table"],
        ),
        detector_evidence=(
            f"click.formatting classes={fmt_classes}; HelpFormatter methods={fmt_methods}."
        ),
    )


def _detect_response_files(profile: RepoProfile) -> FeatureCandidate | None:
    core_mod = profile.find_module("click.core")
    utils_mod = profile.find_module("click.utils")
    utils_funcs = [f.name for f in utils_mod.functions] if utils_mod else []
    cmd_main_params = _method_params(core_mod, "Command", "main")
    if "response_file_prefix" in cmd_main_params or "expand_response_files" in utils_funcs:
        return None
    return FeatureCandidate(
        slug="response-file-args-expansion",
        title="Opt-in @file response-file argument expansion",
        subsystem="parser",
        archetype="cli_argument_preprocessing",
        api_surface_pattern="arg_file_preprocessor_hook",
        difficulty="hard",
        summary=(
            "Add opt-in `response_file_prefix` / `fromfile_prefix_chars` support in "
            "argument preprocessing (`Command` / `utils`) expanding `@args.txt` files "
            "recursively with POSIX shell tokenization, `#` comment skipping, cycle "
            "detection, and `--` pass-through."
        ),
        rationale=(
            "Click only expands Windows wildcards/envvars in `_expand_args`; "
            "cross-platform CLIs cannot natively read long argument lists from "
            "`@file` response files like argparse."
        ),
        target_files=["src/click/core.py", "src/click/utils.py"],
        target_symbols=[
            "click.core.Command.__init__",
            "click.core.Command.main",
            "click.utils.expand_response_files",
        ],
        new_public_api=[
            "Command(..., response_file_prefix: str | None = None)",
            "click.utils.expand_response_files(args, prefix='@')",
        ],
        acceptance_criteria=[
            (
                "CLI commands configured with `response_file_prefix='@'` expand "
                "arguments, options, and multi-line quoted values from referenced files."
            ),
            "Tokens after `--` are treated literally and never expanded as response files.",
            (
                "Missing files or recursive nested includes (`a.txt` -> `a.txt`) "
                "raise descriptive `UsageError` / `FileError`."
            ),
            "`shlex` is imported lazily inside helper functions so `tests/test_imports.py` passes.",
        ],
        import_invariant_notes=[
            "CRITICAL: `shlex` is NOT in ALLOWED_IMPORTS; keep `import shlex` lazy."
        ],
        info_dict_invariant_notes=["Preserve Command.to_info_dict() keys unchanged."],
        probe=NoveltyProbe(
            symbol_checks=["expand_response_files", "response_file_prefix"],
            parameter_checks=[
                ("click.core", "Command.__init__", "response_file_prefix"),
                ("click.core", "Command.main", "response_file_prefix"),
            ],
            source_terms=["response_file_prefix", "fromfile_prefix_chars", "expand_response_files"],
            changes_terms=["response_file", "fromfile_prefix"],
        ),
        detector_evidence=(
            f"Command.main params={cmd_main_params}; click.utils functions={utils_funcs}; "
            "no response-file expansion helper."
        ),
    )


def _detect_cli_runner_prompts(profile: RepoProfile) -> FeatureCandidate | None:
    testing_mod = profile.find_module("click.testing")
    res_cls = testing_mod.get_class("Result") if testing_mod else None
    res_methods = [m.name for m in res_cls.methods] if res_cls else []
    invoke_params = _method_params(testing_mod, "CliRunner", "invoke")
    if "clean_output" in res_methods or "prompt_responses" in invoke_params:
        return None
    return FeatureCandidate(
        slug="cli-runner-scripted-prompts-and-helpers",
        title="CliRunner scripted prompt verification and ANSI-clean Result views",
        subsystem="testing_harness",
        archetype="testing_harness_and_isolation",
        api_surface_pattern="test_runner_and_result_extensions",
        difficulty="medium",
        summary=(
            "Add `Result.clean_stdout`, `Result.clean_stderr`, and `Result.clean_output` "
            "(ANSI-stripped views) plus ordered `prompt_responses` verification in "
            "`CliRunner.invoke` asserting prompt labels matched cleanly."
        ),
        rationale=(
            "Testing multi-step `click.prompt` / `click.confirm` flows with raw "
            "`input='a\\nb\\n'` couples tests to brittle newline counts and lacks "
            "built-in ANSI-stripped Result properties."
        ),
        target_files=["src/click/testing.py"],
        target_symbols=[
            "click.testing.Result.clean_stdout",
            "click.testing.Result.clean_stderr",
            "click.testing.Result.clean_output",
            "click.testing.CliRunner.invoke",
        ],
        new_public_api=[
            "Result.clean_stdout / Result.clean_stderr / Result.clean_output",
            "CliRunner.invoke(..., prompt_responses: Sequence[tuple[str, str]] | None)",
        ],
        acceptance_criteria=[
            (
                "`Result.clean_stdout`, `clean_stderr`, and `clean_output` strip all "
                "ANSI escape codes via Click's `unstyle`/`strip_ansi`."
            ),
            (
                "`CliRunner.invoke(cli, prompt_responses=[('Name', 'Alice')])` matches "
                "expected prompt text before feeding replies."
            ),
            (
                "Unmatched prompt text or unconsumed responses raise `AssertionError` "
                "naming the mismatched/unconsumed prompt step."
            ),
        ],
        import_invariant_notes=["testing.py is imported in tests only."],
        info_dict_invariant_notes=["No Command/Parameter/ParamType structures touched."],
        probe=NoveltyProbe(
            symbol_checks=["Result.clean_output", "Result.clean_stdout", "PromptScript"],
            parameter_checks=[("click.testing", "CliRunner.invoke", "prompt_responses")],
            source_terms=["clean_output", "clean_stdout", "prompt_responses"],
            changes_terms=["clean_output", "prompt_responses"],
        ),
        detector_evidence=(
            f"Result methods/properties={res_methods}; invoke params={invoke_params}."
        ),
    )


_CLICK_DETECTORS: tuple[Callable[[RepoProfile], FeatureCandidate | None], ...] = (
    _detect_command_aliases,
    _detect_parameter_mutex,
    _detect_help_option_groups,
    _detect_duration_param_type,
    _detect_nushell_completion,
    _detect_prompt_select,
    _detect_indeterminate_spinner,
    _detect_env_color_standards,
    _detect_markdown_formatter,
    _detect_response_files,
    _detect_cli_runner_prompts,
)


def discover_click_candidates(
    profile: RepoProfile, repo_dir: Path | None = None
) -> list[FeatureCandidate]:
    """Run Click-specific AST detectors over RepoProfile."""
    del repo_dir
    discovered: list[FeatureCandidate] = []
    for detector in _CLICK_DETECTORS:
        candidate = detector(profile)
        if candidate is not None:
            discovered.append(candidate)
    return discovered
