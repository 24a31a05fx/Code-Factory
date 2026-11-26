"""Layer C isolated curated specification blueprints for Click 8.5.1 tasks."""

from __future__ import annotations

from dataclasses import dataclass

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import LLMClient
from code_factory.ideation.models import FeatureCandidate
from code_factory.strategies.generic_specs import apply_optional_llm_spec_refinement
from code_factory.synthesis.models import TaskSpecification


@dataclass(frozen=True)
class _SpecBlueprint:
    problem_statement: str
    objective: str
    requirements: list[str]
    public_api_contract: list[str]
    acceptance_criteria: list[str]
    relevant_modules: list[str]
    compatibility_constraints: list[str]
    relevant_regression_files: list[str]


_CLICK_CURATED_BLUEPRINTS: dict[str, _SpecBlueprint] = {
    "command-aliases": _SpecBlueprint(
        problem_statement=(
            "Real-world multi-command Click CLIs frequently expose short or familiar aliases "
            "(such as `co` for `checkout` or `st` for `status`). Currently in Click 8.5.1, "
            "`Command` and `Group` map only single canonical names inside `Group.commands`, "
            "forcing application authors to subclass `Group` and rewrite command lookup, "
            "help rendering, suggestion hints, and shell completion by hand."
        ),
        objective=(
            "Add first-class command alias registration and dispatch support to `Command` "
            "and `Group` while preserving single canonical command listings and backwards "
            "compatibility with `CommandCollection`, `Context.to_info_dict()`, and `pickle`."
        ),
        requirements=[
            (
                "Extend `Command.__init__` with optional keyword/parameter "
                "`aliases: cabc.Sequence[str] | None = None` storing a tuple of unique, "
                "non-empty alias strings on `self.aliases` (defaults to `()`). Reject "
                "bare `str`/`bytes` values with `TypeError` and reject empty/whitespace "
                "strings, duplicates, or aliases equal to `self.name` with `ValueError`."
            ),
            (
                "Extend `Group.add_command(cmd, name=None, *, aliases=None)` so callers can "
                "register aliases either on the command itself or when attaching it to a group "
                "(with explicit `add_command(..., aliases=...)` taking precedence when not "
                "`None`). Initial commands passed via `Group(commands=...)` must also have "
                "their `cmd.aliases` registered cleanly."
            ),
            (
                "Validate collisions at registration time: raise `ValueError` if an alias "
                "collides with the canonical command name, another registered command name "
                "in the group, or an alias already assigned to a different command."
            ),
            (
                "Add `Group.resolve_alias(cmd_name: str) -> str` returning the canonical "
                "command name when `cmd_name` is a registered alias, or `cmd_name` unchanged "
                "otherwise. Support lookup in `Group.get_command` and "
                "`Group.resolve_command` (so both aliases and `token_normalize_func`-"
                "normalized aliases resolve to the canonical command name in "
                "`ctx.invoked_subcommand` and `sub_ctx.info_name`)."
            ),
            (
                "Keep `Group.list_commands` returning canonical names only. Update "
                "`Group.format_commands` to display aliases inline alongside the canonical "
                "name in the format `name (alias1, alias2)` (computing column padding width "
                "against the formatted label and preserving clean layout when a command has "
                "no aliases). Include registered aliases in `NoSuchCommand` `possibilities` "
                "and `Group.shell_complete` suggestions for visible subcommands."
            ),
        ],
        public_api_contract=[
            (
                "`click.Command(..., aliases: Sequence[str] | None = None)` "
                "-> `.aliases: tuple[str, ...]`"
            ),
            (
                "`click.Group.add_command(cmd, name=None, *, "
                "aliases: Sequence[str] | None = None)`"
            ),
            "`click.Group.resolve_alias(cmd_name: str) -> str`",
            "`@click.command(aliases=[...])` and `@group.command(aliases=[...])` forwarding",
        ],
        acceptance_criteria=[
            (
                "1. Invoking a group via any registered alias (`@group.command(aliases=...)` "
                "or `group.add_command(cmd, aliases=...)`) runs the target command cleanly, "
                "sets `ctx.invoked_subcommand` and child `ctx.info_name` to the canonical "
                "name, and inherits `default_map` entries keyed by canonical command name."
            ),
            (
                "2. `CommandCollection` groups transparently resolve aliases defined on "
                "source groups, and `token_normalize_func` applies consistently to aliases."
            ),
            (
                "3. Invalid alias inputs (bare string `'co'`, empty/whitespace `''`, duplicate "
                "aliases within a command, self-aliasing, or alias collisions with existing "
                "commands or aliases on a `Group`) raise `TypeError` or `ValueError` eagerly."
            ),
            (
                "4. `Group.format_commands` (`--help`) renders aliased commands once as "
                "`<name> (<a1>, <a2>)` while keeping unaliased command help output unchanged."
            ),
            (
                "5. Misspelled commands raise `NoSuchCommand` whose `possibilities` include "
                "registered aliases, and `Group.shell_complete` offers non-hidden alias "
                "completions matching `incomplete`."
            ),
            (
                "6. `Command.to_info_dict()` and `Group.to_info_dict()` preserve identical "
                "keys for unaliased commands (passing `tests/test_info_dict.py`), and "
                "`copy.deepcopy`/`pickle` continue to succeed."
            ),
        ],
        relevant_modules=["src/click/core.py"],
        compatibility_constraints=[
            (
                "Preserve `tests/test_info_dict.py` exact dictionary schemas when "
                "aliases are unset."
            ),
            "Obey `tests/test_imports.py` ALLOWED_IMPORTS (no non-allowlisted imports).",
            "Preserve `CommandCollection`, `chain=True`, `copy.deepcopy`, and `pickle`.",
            "Produce zero warnings under `filterwarnings = ['error']`.",
        ],
        relevant_regression_files=[
            "tests/test_commands.py",
            "tests/test_command_decorators.py",
            "tests/test_custom_classes.py",
            "tests/test_normalization.py",
            "tests/test_info_dict.py",
            "tests/test_imports.py",
            "tests/test_shell_completion.py",
        ],
    ),
    "duration-param-type": _SpecBlueprint(
        problem_statement=(
            "Click provides built-in `ParamType` converters for dates (`DateTime`), numbers "
            "(`INT`, `FLOAT`, `IntRange`, `FloatRange`), choices (`Choice`), files/paths, and "
            "UUIDs, but lacks any built-in type for human-readable durations such as timeouts, "
            "TTLs, or retry backoffs (`30s`, `5m`, `1h30m`, `500ms`)."
        ),
        objective=(
            "Implement `click.Duration` (`Duration` subclass of `ParamType[timedelta]`) "
            "and default singleton `click.DURATION` inside `click.types` (exported at package "
            "root `click`), parsing single, compound, and plain-numeric duration strings into "
            "`datetime.timedelta` with optional lower/upper range validation."
        ),
        requirements=[
            (
                "Add `Duration(ParamType[timedelta])` in `src/click/types.py` with `name = "
                "'duration'` and constructor `Duration(default_unit: str = 's', "
                "min: timedelta | None = None, max: timedelta | None = None, "
                "allow_negative: bool = False)`."
            ),
            (
                "Support case-insensitive units: `ms` (milliseconds), `s` (seconds), `m` "
                "(minutes), `h` (hours), `d` (days), and `w` (weeks). Reject unsupported "
                "`default_unit` values or `min > max` in `__init__` with `ValueError`."
            ),
            (
                "Convert strings consisting of a single `<num><unit>`, multi-segment compound "
                "expressions (contiguous like `'1h30m'` or whitespace-separated like "
                "`'2d 4h 500ms'`), or plain int/float values interpreted using `default_unit`. "
                "Support leading `+` or `-` signs (failing unless `allow_negative=True`). "
                "Pass existing `datetime.timedelta` objects through validation."
            ),
            (
                "Reject empty strings, malformed tokens, stray embedded signs (`'1h-30m'`), "
                "unknown units, overflows, negative results when disallowed, and values "
                "outside `[min, max]` via `self.fail(..., param=param, ctx=ctx)`."
            ),
            (
                "Implement `Duration.to_info_dict()` returning `DurationInfoDict` with keys "
                "`param_type='Duration'`, `name='duration'`, `default_unit`, `min` "
                "(`float | None` seconds), `max` (`float | None` seconds), and "
                "`allow_negative`, plus `DURATION = Duration()` exported from both "
                "`click.types` and `click`."
            ),
        ],
        public_api_contract=[
            "`click.Duration(default_unit='s', min=None, max=None, allow_negative=False)`",
            "`click.DURATION` default instance of `Duration()`",
            "`Duration.convert(value, param, ctx) -> datetime.timedelta`",
            "`Duration.to_info_dict() -> DurationInfoDict`",
        ],
        acceptance_criteria=[
            (
                "1. `Duration()` parses `ms`, `s`, `m`, `h`, `d`, `w` units (single, "
                "fractional, case-insensitive, contiguous or spaced compound forms) into "
                "accurate `datetime.timedelta` values."
            ),
            (
                "2. Plain numeric CLI arguments (or `int`/`float` inputs) scale according to "
                "`default_unit`, and `timedelta` inputs pass bounds validation unchanged."
            ),
            (
                "3. Leading negative expressions fail with `BadParameter` by default and "
                "succeed cleanly when `allow_negative=True`; out-of-range values violating "
                "`min` or `max` raise `BadParameter` with descriptive messages."
            ),
            (
                "4. Empty strings, unknown units, malformed tokens, non-numeric inputs, and "
                "embedded signs raise `BadParameter`; bad `__init__` configs (`default_unit`, "
                "`min > max`) raise `ValueError`."
            ),
            (
                "5. `click.Duration` and `click.DURATION` work seamlessly as `@click.option("
                "'--timeout', type=click.DURATION)` defaults/prompts/envvars, expose expected "
                "`to_info_dict()` keys, and preserve `tests/test_imports.py` & "
                "`tests/test_info_dict.py`."
            ),
        ],
        relevant_modules=["src/click/types.py", "src/click/__init__.py"],
        compatibility_constraints=[
            "Import `timedelta` from already-allowed stdlib module `datetime` and `re`.",
            "Never alter existing `ParamType` `to_info_dict()` schemas in `test_info_dict.py`.",
            "Pass `test_light_imports` (`tests/test_imports.py`) and zero-warning policy.",
        ],
        relevant_regression_files=[
            "tests/test_types/test_ParamType.py",
            "tests/test_types/test_IntRange.py",
            "tests/test_types/test_Choice.py",
            "tests/test_types/test_convert_type.py",
            "tests/test_imports.py",
            "tests/test_info_dict.py",
        ],
    ),
    "indeterminate-progressbar-spinner": _SpecBlueprint(
        problem_statement=(
            "Click's `progressbar()` raises `TypeError('iterable or length is required')` "
            "whenever neither total length nor an iterable is passed upfront, making it "
            "impossible to show clean cycling spinner feedback for unbounded network polls, "
            "queue consumers, or multi-stage tasks of unknown step count."
        ),
        objective=(
            "Add a `spinner` parameter (named presets or custom frame sequences) to "
            "`click.progressbar()` and `click._termui_impl.ProgressBar`, allowing "
            "indeterminate progress indicators without `iterable` or `length` while also "
            "supporting spinner display alongside sized bars."
        ),
        requirements=[
            (
                "Define `SPINNER_PRESETS: dict[str, tuple[str, ...]]` in "
                "`click._termui_impl` with deterministic ASCII presets including at least "
                "`'line'`, `'dots'`, `'arrow'`, and `'pulse'`."
            ),
            (
                "Extend `click.termui.progressbar(...)` (all `@t.overload` signatures and "
                "implementation) and `ProgressBar.__init__(...)` with "
                "`spinner: str | cabc.Sequence[str] | None = None`."
            ),
            (
                "Validate `spinner`: unknown preset names, bare empty strings, empty lists, "
                "or sequences containing empty/non-`str` frames must raise `ValueError`. "
                "Reject passing nothing when `spinner is None` (`iterable is None and length "
                "is None`) with the existing `TypeError('iterable or length is required')`."
            ),
            (
                "When `spinner is not None` and both `iterable` and `length` are `None`, "
                "allow construction in indeterminate mode (`self.length = None`, safe empty "
                "iterator), advance the spinner frame index on each rendered update step, "
                "and ensure `format_bar()` emits the active frame cleanly (or "
                "`f'{frame} {bar}'` when combined with a known `length`/`iterable`)."
            ),
            (
                "Ensure `bar.update(...)`, `bar.format_progress_line()`, `bar.finish()`, and "
                "context-manager exit work cleanly without `ZeroDivisionError` or stale "
                "formatting when `length is None`."
            ),
        ],
        public_api_contract=[
            "`click.progressbar(..., spinner: str | Sequence[str] | None = None)`",
            "`click._termui_impl.ProgressBar(..., spinner: str | Sequence[str] | None = None)`",
            "`click._termui_impl.SPINNER_PRESETS`",
        ],
        acceptance_criteria=[
            (
                "1. `with click.progressbar(spinner='line', file=tty_stream) as bar:` "
                "constructs without `iterable` or `length` and cycles through `'line'` "
                "frames on repeated `bar.update(1)` calls."
            ),
            (
                "2. Custom frame sequences like `spinner=['[1]', '[2]', '[3]']` wrap around "
                "cleanly modulo frame count, and combining `spinner` with `length=4` renders "
                "both the spinner frame and the fill bar."
            ),
            (
                "3. Unknown preset names or empty frame sequences raise `ValueError`, whereas "
                "`click.progressbar()` with `spinner=None` still raises `TypeError`."
            ),
            (
                "4. `format_progress_line()` and non-TTY streams emit clean output (`label` "
                "once on non-TTY) without raising warnings or exceptions on exit."
            ),
        ],
        relevant_modules=[
            "src/click/termui.py",
            "src/click/_termui_impl.py",
        ],
        compatibility_constraints=[
            "Keep lazy import of `_termui_impl` inside `termui.progressbar()` intact.",
            "Preserve `test_progressbar_init_exceptions` and all existing `progressbar` tests.",
            "Zero warnings under `filterwarnings = ['error']`.",
        ],
        relevant_regression_files=[
            "tests/test_termui.py",
            "tests/test_imports.py",
        ],
    ),
    "env-color-standards": _SpecBlueprint(
        problem_statement=(
            "Modern CLI tooling follows the cross-ecosystem `NO_COLOR` (no-color.org) and "
            "`FORCE_COLOR` conventions so users and CI pipelines can control ANSI output "
            "uniformly across tools. Click 8.5.1 checks only TTY state and `Context.color`, "
            "ignoring both environment variables."
        ),
        objective=(
            "Integrate `NO_COLOR` and `FORCE_COLOR` policy resolution into Click's color "
            "default and ANSI stripping logic (`click.globals.resolve_color_default` and "
            "`click._compat.should_strip_ansi`) with a strict precedence hierarchy."
        ),
        requirements=[
            (
                "Update `click.globals.resolve_color_default(color: bool | None = None)` "
                "and `click._compat.should_strip_ansi(stream=None, color=None)` to honor "
                "`NO_COLOR` and `FORCE_COLOR` whenever automatic color detection applies."
            ),
            (
                "Enforce exact precedence (highest to lowest): (1) explicit `color=True` or "
                "`color=False` argument, (2) active `Context.color` when not `None`, "
                "(3) `NO_COLOR` when present and non-empty (`os.environ.get('NO_COLOR')`), "
                "(4) `FORCE_COLOR` when present and active (non-empty and lowercased stripped "
                "value not in `{'0', 'false', 'no'}`), (5) TTY / Jupyter stream detection."
            ),
            (
                "Ensure `NO_COLOR=''` (empty string) and `FORCE_COLOR='0'` / `'false'` / "
                "`'no'` / `''` are treated as inactive rather than overriding TTY detection."
            ),
            (
                "Ensure `NO_COLOR` wins over `FORCE_COLOR` when both are non-empty, "
                "and explicit `echo(..., color=True)` or `Context(color=True)` overrides it."
            ),
            (
                "Keep `_PagerWriter` handling (`hasattr(stream, 'color')`) untouched and "
                "preserve baseline behavior when neither `NO_COLOR` nor `FORCE_COLOR` is set."
            ),
        ],
        public_api_contract=[
            "`click.globals.resolve_color_default(color: bool | None = None) -> bool | None`",
            "`click._compat.should_strip_ansi(stream=None, color: bool | None = None) -> bool`",
            "CLI `echo`, `secho`, help text, and errors honoring `NO_COLOR`/`FORCE_COLOR`",
        ],
        acceptance_criteria=[
            (
                "1. Setting non-empty `NO_COLOR='1'` makes `resolve_color_default()` return "
                "`False`, `should_strip_ansi(tty_stream, None)` return `True`, and "
                "`click.secho`/`CliRunner.invoke(..., color=True)` without explicit code "
                "`color=True` to emit ANSI-free plain text."
            ),
            (
                "2. Setting active `FORCE_COLOR='1'` (with `NO_COLOR` absent or empty) causes "
                "`resolve_color_default()` to return `True` and preserves ANSI codes in piped/"
                "non-TTY streams and default `CliRunner().invoke(...)` runs."
            ),
            (
                "3. Precedence holds cleanly: `NO_COLOR='1'` overrides `FORCE_COLOR='1'`; "
                "explicit `color=True` or `Context(color=True)` overrides `NO_COLOR='1'`; "
                "`Context(color=False)` overrides `FORCE_COLOR='1'`."
            ),
            (
                "4. Inactive values (`NO_COLOR=''`, `FORCE_COLOR='0'`, `FORCE_COLOR='false'`, "
                "`FORCE_COLOR='no'`, `FORCE_COLOR=''`) leave default TTY behavior untouched."
            ),
            (
                "5. Passes `tests/test_imports.py`, `tests/test_compat.py`, "
                "`tests/test_utils/test_echo.py`, and `tests/test_testing.py`."
            ),
        ],
        relevant_modules=["src/click/globals.py", "src/click/_compat.py"],
        compatibility_constraints=[
            "Only use allowlisted stdlib module `os` (already in `ALLOWED_IMPORTS`).",
            "Preserve `test_compat.py::test_should_strip_ansi` and `CliRunner` isolation.",
            "Zero warnings under `filterwarnings = ['error']`.",
        ],
        relevant_regression_files=[
            "tests/test_compat.py",
            "tests/test_testing.py",
            "tests/test_utils/test_echo.py",
            "tests/test_termui.py",
            "tests/test_imports.py",
        ],
    ),
    "cli-runner-scripted-prompts-and-helpers": _SpecBlueprint(
        problem_statement=(
            "Testing Click commands with styled ANSI output or multi-step interactive prompts "
            "currently requires manual ANSI stripping and fragile newline-delimited `input` "
            "strings that fail with opaque `EOFError`/`Abort` messages without identifying "
            "which prompt mismatched or ran out of scripted answers."
        ),
        objective=(
            "Enhance `click.testing.Result` with ANSI-stripped view properties "
            "(`clean_stdout`, `clean_stderr`, `clean_output`) and extend `CliRunner.invoke` "
            "with ordered `prompt_responses` validation for interactive CLI workflows."
        ),
        requirements=[
            (
                "Add three read-only `@property` accessors to `click.testing.Result`: "
                "`clean_stdout`, `clean_stderr`, and `clean_output`, each returning the "
                "corresponding property text with ANSI escape sequences removed via "
                "`_compat.strip_ansi`."
            ),
            (
                "Extend `CliRunner.invoke(..., prompt_responses: "
                "cabc.Sequence[tuple[str, str]] | None = None)` alongside existing args."
            ),
            (
                "Validate inputs eagerly: passing both `input` (non-`None`) and "
                "`prompt_responses` (non-`None`) raises `ValueError`; malformed entries in "
                "`prompt_responses` (not 2-tuples of `str`) raise `ValueError`/`TypeError`."
            ),
            (
                "During isolated prompt execution (`visible_prompt_func` and "
                "`hidden_prompt_func`), pop the next `(expected_substr, reply)` pair, check "
                "`expected_substr in strip_ansi(prompt or '')`, raise `AssertionError` naming "
                "expected/actual prompt text on mismatch or exhausted responses, and record "
                "output faithfully (`hidden_input` must not echo the secret reply)."
            ),
            (
                "After command execution finishes normally without exception, verify all "
                "`prompt_responses` entries were consumed; if unconsumed steps remain, fail "
                "with a descriptive `AssertionError` respecting `catch_exceptions` (propagated "
                "when `catch_exceptions=False`, recorded in `Result.exception` with "
                "`exit_code=1` when `catch_exceptions=True`)."
            ),
        ],
        public_api_contract=[
            "`Result.clean_stdout -> str`",
            "`Result.clean_stderr -> str`",
            "`Result.clean_output -> str`",
            (
                "`CliRunner.invoke(..., "
                "prompt_responses: Sequence[tuple[str, str]] | None = None)`"
            ),
        ],
        acceptance_criteria=[
            (
                "1. `Result.clean_stdout`, `Result.clean_stderr`, and `Result.clean_output` "
                "strip SGR and CSI ANSI codes while `stdout`, `stderr`, and `output` remain "
                "verbatim."
            ),
            (
                "2. `CliRunner().invoke(cli, prompt_responses=[...])` drives multi-step "
                "`click.prompt`, `click.confirm`, and `hide_input=True` password/confirmation "
                "prompts in order without leaking hidden replies into captured output."
            ),
            (
                "3. Passing both `input` and `prompt_responses` raises `ValueError`; prompt "
                "text mismatches, exhausted scripted replies, or leftover unconsumed replies "
                "produce `AssertionError` naming the step (honoring `catch_exceptions`)."
            ),
            (
                "4. Standard `CliRunner.invoke` calls without `prompt_responses` remain "
                "100% compatible with existing tests."
            ),
        ],
        relevant_modules=["src/click/testing.py"],
        compatibility_constraints=[
            (
                "Preserve `CliRunner.isolation()` return value, `Result` constructor, "
                "and `capture='sys'|'fd'` behavior."
            ),
            "Obey `tests/test_imports.py` (`testing.py` stays detached from `click`).",
            "Zero warnings under `filterwarnings = ['error']`.",
        ],
        relevant_regression_files=[
            "tests/test_testing.py",
            "tests/test_stream_lifecycle.py",
            "tests/test_imports.py",
        ],
    ),
}

class ClickCuratedSpecStrategy:
    """Verified deterministic specification blueprints for the 5 Click shortlist tasks."""

    strategy_id = "click_curated_spec"

    def supports_spec(self, candidate: FeatureCandidate, profile: RepoProfile) -> bool:
        del profile
        return candidate.slug in _CLICK_CURATED_BLUEPRINTS

    def synthesize_specification(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> TaskSpecification:
        if candidate.slug not in _CLICK_CURATED_BLUEPRINTS:
            raise KeyError(
                f"No curated Click specification blueprint defined for {candidate.slug!r}."
            )
        bp = _CLICK_CURATED_BLUEPRINTS[candidate.slug]
        base_spec = TaskSpecification(
            slug=candidate.slug,
            title=candidate.title,
            subsystem=candidate.subsystem,
            archetype=candidate.archetype,
            api_surface_pattern=candidate.api_surface_pattern,
            difficulty=candidate.difficulty,
            base_commit=profile.integrity.head_commit,
            problem_statement=bp.problem_statement,
            objective=bp.objective,
            requirements=list(bp.requirements),
            public_api_contract=list(bp.public_api_contract),
            acceptance_criteria=list(bp.acceptance_criteria),
            relevant_modules=list(bp.relevant_modules),
            compatibility_constraints=list(bp.compatibility_constraints),
            relevant_regression_tests=list(bp.relevant_regression_files),
            instruction_markdown="",
            generation_mode="deterministic_blueprint",
        )
        return apply_optional_llm_spec_refinement(
            base_spec,
            candidate,
            profile,
            strategy_id=self.strategy_id,
            llm_client=llm_client,
            allow_fallback=allow_fallback,
        )
