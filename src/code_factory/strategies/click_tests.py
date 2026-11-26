"""Layer C isolated curated black-box pytest suites for Click 8.5.1 tasks."""

from __future__ import annotations

from collections.abc import Sequence

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import GenerationProvenance, LLMClient
from code_factory.strategies.test_validator import (
    select_pass_to_pass_ids,
    validate_feature_tests_candidate,
)
from code_factory.synthesis.models import FeatureTestBundle, TaskSpecification

_COMMAND_ALIASES_TESTS = '''"""Independent acceptance tests for first-class command aliases."""

from __future__ import annotations

import copy
import pickle

import pytest

import click
from click.testing import CliRunner


def _top_callback() -> None:
    click.echo("top")


def test_command_aliases_attribute_and_validation() -> None:
    cmd = click.Command("checkout", aliases=["co", "chk"])
    assert cmd.aliases == ("co", "chk")

    plain = click.Command("plain")
    assert plain.aliases == ()

    with pytest.raises(TypeError):
        click.Command("bad", aliases="co")  # type: ignore[arg-type]

    with pytest.raises(TypeError):
        click.Command("bad-bytes", aliases=b"co")  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        click.Command("empty", aliases=[""])

    with pytest.raises(ValueError):
        click.Command("whitespace", aliases=["   "])

    with pytest.raises(ValueError):
        click.Command("duplicate", aliases=["co", "co"])

    with pytest.raises(ValueError):
        click.Command("self", aliases=["self"])


def test_group_alias_dispatch_and_canonical_context() -> None:
    seen: list[tuple[str | None, str | None]] = []

    @click.group()
    @click.pass_context
    def cli(ctx: click.Context) -> None:
        seen.append(("group", ctx.invoked_subcommand))

    @cli.command(aliases=["st", "stat"])
    @click.option("--short", is_flag=True)
    @click.pass_context
    def status(ctx: click.Context, short: bool) -> None:
        seen.append(("info_name", ctx.info_name))
        click.echo(f"status short={short}")

    runner = CliRunner()
    res = runner.invoke(
        cli,
        ["st"],
        default_map={"status": {"short": True}},
    )
    assert res.exit_code == 0
    assert res.output == "status short=True\\n"
    assert ("group", "status") in seen
    assert ("info_name", "status") in seen

    res2 = runner.invoke(cli, ["stat", "--short"])
    assert res2.exit_code == 0
    assert res2.output == "status short=True\\n"
    assert cli.resolve_alias("st") == "status"
    assert cli.resolve_alias("unknown") == "unknown"


def test_add_command_aliases_group_init_and_collisions() -> None:
    @click.command(aliases=["old"])
    def deploy() -> None:
        click.echo("deployed")

    @click.command()
    def build() -> None:
        click.echo("built")

    cli = click.Group()
    cli.add_command(build, aliases=["b"])
    cli.add_command(deploy, aliases=["d", "ship"])

    assert cli.resolve_alias("old") == "old"
    assert cli.resolve_alias("d") == "deploy"
    assert cli.list_commands(click.Context(cli)) == ["build", "deploy"]

    runner = CliRunner()
    assert runner.invoke(cli, ["ship"]).output == "deployed\\n"

    # Initial commands passed cleanly to Group(commands=[...])
    cmd_init = click.Command("clean", aliases=["cl"])
    grouped = click.Group(commands=[cmd_init])
    assert grouped.resolve_alias("cl") == "clean"

    # Collisions raise ValueError
    with pytest.raises(ValueError):
        cli.add_command(click.Command("other"), aliases=["b"])

    with pytest.raises(ValueError):
        cli.add_command(click.Command("existing"), aliases=["build"])

    with pytest.raises(ValueError):
        cli.add_command(click.Command("ship"))


def test_command_collection_normalization_chain_and_help() -> None:
    @click.group()
    def src_a() -> None:
        pass

    @src_a.command(aliases=["Co"])
    def checkout() -> None:
        click.echo("checked out")

    cli = click.CommandCollection(
        sources=[src_a],
        context_settings={"token_normalize_func": str.lower},
    )
    runner = CliRunner()
    assert runner.invoke(cli, ["CO"]).output == "checked out\\n"

    @click.group(chain=True)
    def chained() -> None:
        pass

    @chained.command(aliases=["a1"])
    def alpha() -> None:
        click.echo("alpha")

    @chained.command(aliases=["b1"])
    def beta() -> None:
        click.echo("beta")

    chain_res = runner.invoke(chained, ["a1", "b1"])
    assert chain_res.exit_code == 0
    assert chain_res.output == "alpha\\nbeta\\n"

    help_res = runner.invoke(chained, ["--help"])
    assert "alpha (a1)" in help_res.output
    assert "beta (b1)" in help_res.output


def test_alias_suggestions_shell_completion_info_dict_and_pickle() -> None:
    @click.group()
    def cli() -> None:
        pass

    @cli.command(aliases=["checkout-alias"])
    def checkout() -> None:
        \"\"\"Switch branches.\"\"\"

    @cli.command(hidden=True, aliases=["secret-alias"])
    def secret() -> None:
        pass

    runner = CliRunner()
    err_res = runner.invoke(cli, ["checkout-alia"])
    assert err_res.exit_code == 2
    assert "checkout-alias" in err_res.output

    ctx = click.Context(cli, info_name="cli")
    completions = [item.value for item in cli.shell_complete(ctx, "check")]
    assert "checkout" in completions
    assert "checkout-alias" in completions
    assert [item.value for item in cli.shell_complete(ctx, "secret")] == []

    # Plain unaliased commands preserve exact baseline info_dict keys
    plain = click.Command("plain")
    assert set(plain.to_info_dict(ctx).keys()) == {
        "name",
        "params",
        "help",
        "epilog",
        "short_help",
        "hidden",
        "deprecated",
    }

    @click.command(aliases=["co"])
    def decorated_top() -> None:
        click.echo("top")

    assert decorated_top.aliases == ("co",)

    # Deepcopy and pickle continue cleanly
    top_level_cmd = click.Command("top", callback=_top_callback, aliases=["co"])
    cloned = copy.deepcopy(top_level_cmd)
    assert cloned.aliases == ("co",)
    assert pickle.loads(pickle.dumps(top_level_cmd)).aliases == ("co",)
'''

_DURATION_PARAM_TYPE_TESTS = '''"""Acceptance tests for click.Duration and click.DURATION."""

from __future__ import annotations

from datetime import timedelta

import pytest

import click
from click.testing import CliRunner


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("500ms", timedelta(milliseconds=500)),
        ("30s", timedelta(seconds=30)),
        ("5m", timedelta(minutes=5)),
        ("1.5h", timedelta(hours=1, minutes=30)),
        ("2D", timedelta(days=2)),
        ("1W", timedelta(weeks=1)),
        ("1h30m", timedelta(hours=1, minutes=30)),
        ("2d 4h 500ms", timedelta(days=2, hours=4, milliseconds=500)),
        ("+15s", timedelta(seconds=15)),
        (42, timedelta(seconds=42)),
        (2.5, timedelta(seconds=2.5)),
        (timedelta(minutes=3), timedelta(minutes=3)),
    ],
)
def test_duration_valid_inputs(raw: object, expected: timedelta) -> None:
    assert click.DURATION.convert(raw, None, None) == expected


def test_duration_default_unit_negative_and_bounds() -> None:
    minutes_type = click.Duration(default_unit="m")
    assert minutes_type.convert("5", None, None) == timedelta(minutes=5)
    assert minutes_type.convert(3, None, None) == timedelta(minutes=3)

    bounded = click.Duration(
        min=timedelta(seconds=10),
        max=timedelta(minutes=2),
    )
    assert bounded.convert("10s", None, None) == timedelta(seconds=10)
    assert bounded.convert("2m", None, None) == timedelta(minutes=2)

    with pytest.raises(click.BadParameter):
        bounded.convert("9s", None, None)

    with pytest.raises(click.BadParameter):
        bounded.convert("121s", None, None)

    with pytest.raises(click.BadParameter):
        click.DURATION.convert("-5s", None, None)

    signed = click.Duration(allow_negative=True)
    assert signed.convert("-1m30s", None, None) == -timedelta(seconds=90)
    assert signed.convert(-4, None, None) == -timedelta(seconds=4)


@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "   ",
        "-",
        "1h-30m",
        "10x",
        "abc",
        "1.2.3s",
        True,
        object(),
    ],
)
def test_duration_invalid_inputs_raise_bad_parameter(bad_input: object) -> None:
    with pytest.raises(click.BadParameter):
        click.DURATION.convert(bad_input, None, None)


def test_duration_init_validation_and_info_dict() -> None:
    with pytest.raises(ValueError):
        click.Duration(default_unit="years")

    with pytest.raises(ValueError):
        click.Duration(min=timedelta(seconds=10), max=timedelta(seconds=5))

    custom = click.Duration(
        default_unit="ms",
        min=timedelta(seconds=1),
        max=timedelta(seconds=60),
        allow_negative=True,
    )
    info = custom.to_info_dict()
    assert info == {
        "param_type": "Duration",
        "name": "duration",
        "default_unit": "ms",
        "min": 1.0,
        "max": 60.0,
        "allow_negative": True,
    }


def test_duration_cli_option_envvar_and_prompt() -> None:
    @click.command()
    @click.option("--timeout", type=click.DURATION, default="30s", envvar="APP_TIMEOUT")
    def cli(timeout: timedelta) -> None:
        click.echo(f"timeout={int(timeout.total_seconds())}")

    runner = CliRunner()
    res1 = runner.invoke(cli, [])
    assert res1.exit_code == 0
    assert res1.output == "timeout=30\\n"

    res2 = runner.invoke(cli, [], env={"APP_TIMEOUT": "2m15s"})
    assert res2.exit_code == 0
    assert res2.output == "timeout=135\\n"

    res3 = runner.invoke(cli, ["--timeout", "badunit"])
    assert res3.exit_code == 2
'''

_INDETERMINATE_SPINNER_TESTS = '''"""Independent acceptance tests for progressbar(spinner=...)."""

from __future__ import annotations

import io

import pytest

import click


class _FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_spinner_presets_and_indeterminate_cycling() -> None:
    from click._termui_impl import SPINNER_PRESETS

    for preset in ("line", "dots", "arrow", "pulse"):
        assert preset in SPINNER_PRESETS
        assert len(SPINNER_PRESETS[preset]) >= 2

    tty = _FakeTTY()
    frames_seen: list[str] = []
    with click.progressbar(label="Syncing", spinner="line", file=tty) as bar:
        frames_seen.append(bar.format_progress_line())
        for _ in range(4):
            bar.update(1)
            frames_seen.append(bar.format_progress_line())

    assert frames_seen[0] == "Syncing  [|]"
    assert frames_seen[1] == "Syncing  [/]"
    assert frames_seen[2] == "Syncing  [-]"
    assert frames_seen[3] == "Syncing  [\\\\]"
    assert frames_seen[4] == "Syncing  [|]"
    assert "|" in tty.getvalue()


def test_spinner_custom_sequence_and_sized_combination() -> None:
    tty = _FakeTTY()
    custom_frames = ["[1]", "[2]", "[3]"]
    observed: list[str] = []
    with click.progressbar(
        spinner=custom_frames,
        show_pos=True,
        file=tty,
    ) as bar:
        observed.append(bar.format_progress_line())
        bar.update(1)
        observed.append(bar.format_progress_line())
        bar.update(1)
        observed.append(bar.format_progress_line())
        bar.update(1)
        observed.append(bar.format_progress_line())

    assert observed[0].startswith("  [[1]]  0")
    assert observed[1].startswith("  [[2]]  1")
    assert observed[2].startswith("  [[3]]  2")
    assert observed[3].startswith("  [[1]]  3")

    sized_tty = _FakeTTY()
    with click.progressbar(length=4, width=4, spinner="arrow", file=sized_tty) as bar:
        assert bar.format_bar() == "< ----"
        bar.update(2)
        assert bar.format_bar() == "^ ##--"


def test_spinner_validation_and_typeerror_compatibility() -> None:
    with pytest.raises(TypeError, match="iterable or length is required"):
        click.progressbar()

    for bad_spinner in ("unknown-preset", "", [], ["ok", ""], [123]):
        with pytest.raises(ValueError):
            click.progressbar(spinner=bad_spinner)  # type: ignore[arg-type]


def test_spinner_non_tty_and_finish_lifecycle() -> None:
    buf = io.StringIO()
    with click.progressbar(label="Downloading", spinner="pulse", file=buf) as bar:
        bar.update(1)
        bar.update(1)
        bar.finish()

    assert buf.getvalue() == "Downloading\\n"
'''

_ENV_COLOR_STANDARDS_TESTS = '''"""Acceptance tests for NO_COLOR and FORCE_COLOR standards."""

from __future__ import annotations

import io

import pytest

import click
from click._compat import should_strip_ansi
from click.globals import resolve_color_default
from click.testing import CliRunner


class _FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_no_color_disables_ansi_across_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)

    assert resolve_color_default() is False
    assert should_strip_ansi(_FakeTTY(), None) is True

    @click.command()
    def cli() -> None:
        click.secho("styled", fg="green")

    runner = CliRunner()
    res = runner.invoke(cli, color=True)
    assert res.exit_code == 0
    assert res.output == "styled\\n"


def test_force_color_enables_ansi_on_non_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert resolve_color_default() is True
    assert should_strip_ansi(io.StringIO(), None) is False

    @click.command()
    def cli() -> None:
        click.secho("styled", fg="blue")

    runner = CliRunner()
    res = runner.invoke(cli, color=False)
    assert res.exit_code == 0
    assert res.output == f"{click.style('styled', fg='blue')}\\n"


def test_env_color_precedence_hierarchy(monkeypatch: pytest.MonkeyPatch) -> None:
    # NO_COLOR overrides FORCE_COLOR when both are active
    monkeypatch.setenv("NO_COLOR", "true")
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert resolve_color_default() is False
    assert should_strip_ansi(_FakeTTY(), None) is True

    # Explicit color=True overrides NO_COLOR
    assert resolve_color_default(color=True) is True
    assert should_strip_ansi(_FakeTTY(), True) is False

    # Context.color=True overrides NO_COLOR
    cmd = click.Command("test")
    with click.Context(cmd, color=True):
        assert resolve_color_default() is True

    # Context.color=False overrides FORCE_COLOR
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "yes")
    with click.Context(cmd, color=False):
        assert resolve_color_default() is False


@pytest.mark.parametrize("force_val", ["", "0", "false", "FALSE", " no "])
def test_inactive_env_values_preserve_default_detection(
    monkeypatch: pytest.MonkeyPatch, force_val: str
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert resolve_color_default() is True

    monkeypatch.setenv("NO_COLOR", "")
    monkeypatch.setenv("FORCE_COLOR", force_val)

    assert resolve_color_default() is None
    assert should_strip_ansi(_FakeTTY(), None) is False
    assert should_strip_ansi(io.StringIO(), None) is True


def test_pager_writer_attribute_still_takes_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _PagerDummy:
        color = True

    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    assert should_strip_ansi(_FakeTTY(), None) is True
    assert should_strip_ansi(_PagerDummy(), None) is False  # type: ignore[arg-type]
'''

_CLI_RUNNER_PROMPTS_TESTS = '''"""Acceptance tests for Result.clean_* and prompt_responses."""

from __future__ import annotations

import pytest

import click
from click.testing import CliRunner


def test_result_clean_output_properties_strip_ansi_only() -> None:
    @click.command()
    def cli() -> None:
        click.secho("out line", fg="cyan")
        click.echo(click.style("err line", fg="red"), err=True)

    runner = CliRunner()
    result = runner.invoke(cli, color=True)
    assert result.exit_code == 0
    assert "\\033[" in result.stdout
    assert "\\033[" in result.stderr
    assert "\\033[" in result.output
    assert result.clean_stdout == "out line\\n"
    assert result.clean_stderr == "err line\\n"
    assert result.clean_output == "out line\\nerr line\\n"


def test_prompt_responses_multi_step_and_hidden_prompt() -> None:
    @click.command()
    @click.option("--name", prompt=click.style("User Name", fg="yellow"))
    @click.option("--secret", prompt="API Secret", hide_input=True)
    def auth(name: str, secret: str) -> None:
        proceed = click.confirm("Confirm login")
        click.echo(f"user={name} ok={proceed} len={len(secret)}")

    runner = CliRunner()
    result = runner.invoke(
        auth,
        color=True,
        prompt_responses=[
            ("User Name", "alice"),
            ("API Secret", "top-secret-token"),
            ("Confirm login", "y"),
        ],
    )
    assert result.exit_code == 0
    assert "user=alice ok=True len=16" in result.clean_output
    assert "top-secret-token" not in result.output
    assert "top-secret-token" not in result.clean_output


def test_prompt_responses_validation_and_mismatch_handling() -> None:
    @click.command()
    def wizard() -> None:
        first = click.prompt("First step")
        second = click.prompt("Second step")
        click.echo(f"{first}:{second}")

    runner = CliRunner()

    # Mutually exclusive with input
    with pytest.raises(ValueError):
        runner.invoke(wizard, input="a\\nb\\n", prompt_responses=[("First", "a")])

    # Malformed entries
    with pytest.raises((TypeError, ValueError)):
        runner.invoke(wizard, prompt_responses=["bad"])  # type: ignore[list-item]

    with pytest.raises((TypeError, ValueError)):
        runner.invoke(wizard, prompt_responses=[("only-one",)])  # type: ignore[list-item]

    # Prompt mismatch respects catch_exceptions=False and True
    with pytest.raises(AssertionError, match="Wrong prompt"):
        runner.invoke(
            wizard,
            catch_exceptions=False,
            prompt_responses=[("Wrong prompt", "x"), ("Second", "y")],
        )

    caught_mismatch = runner.invoke(
        wizard,
        catch_exceptions=True,
        prompt_responses=[("Wrong prompt", "x")],
    )
    assert caught_mismatch.exit_code == 1
    assert isinstance(caught_mismatch.exception, AssertionError)

    # Exhausted responses raise AssertionError
    exhausted = runner.invoke(
        wizard,
        catch_exceptions=True,
        prompt_responses=[("First step", "only-one")],
    )
    assert exhausted.exit_code == 1
    assert isinstance(exhausted.exception, AssertionError)


def test_unconsumed_prompt_responses_fail_respecting_catch_exceptions() -> None:
    @click.command()
    def single_prompt() -> None:
        val = click.prompt("Target")
        click.echo(val)

    runner = CliRunner()
    caught = runner.invoke(
        single_prompt,
        catch_exceptions=True,
        prompt_responses=[("Target", "ok"), ("Unused", "never")],
    )
    assert caught.exit_code == 1
    assert isinstance(caught.exception, AssertionError)
    assert "Unused" in str(caught.exception)

    with pytest.raises(AssertionError, match="Unused"):
        runner.invoke(
            single_prompt,
            catch_exceptions=False,
            prompt_responses=[("Target", "ok"), ("Unused", "never")],
        )
'''

_TEST_TEMPLATES: dict[str, tuple[str, str]] = {
    "command-aliases": ("test_feature_command_aliases.py", _COMMAND_ALIASES_TESTS),
    "duration-param-type": (
        "test_feature_duration_param_type.py",
        _DURATION_PARAM_TYPE_TESTS,
    ),
    "indeterminate-progressbar-spinner": (
        "test_feature_indeterminate_progressbar_spinner.py",
        _INDETERMINATE_SPINNER_TESTS,
    ),
    "env-color-standards": (
        "test_feature_env_color_standards.py",
        _ENV_COLOR_STANDARDS_TESTS,
    ),
    "cli-runner-scripted-prompts-and-helpers": (
        "test_feature_cli_runner_scripted_prompts.py",
        _CLI_RUNNER_PROMPTS_TESTS,
    ),
}


class ClickCuratedTestStrategy:
    """Verified deterministic black-box feature tests isolated from patch implementations."""

    strategy_id = "click_curated_black_box_tests"

    def supports_tests(self, spec: TaskSpecification, profile: RepoProfile) -> bool:
        del profile
        return spec.slug in _TEST_TEMPLATES

    def synthesize_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> FeatureTestBundle:
        del llm_client, allow_fallback
        if spec.slug not in _TEST_TEMPLATES:
            raise KeyError(
                f"No curated Click black-box test template defined for {spec.slug!r}."
            )
        filename, test_source = _TEST_TEMPLATES[spec.slug]
        valid, fail_to_pass_ids, errors = validate_feature_tests_candidate(
            test_filename=filename,
            test_source=test_source,
            spec=spec,
        )
        if not valid:
            raise ValueError("; ".join(errors))

        relevant_files = list(
            dict.fromkeys([*spec.relevant_regression_tests, *mandatory_regression_files])
        )
        pass_to_pass_ids = select_pass_to_pass_ids(profile, relevant_files)
        prov = GenerationProvenance(
            stage="tests",
            strategy_id=self.strategy_id,
            mode="deterministic",
        )
        return FeatureTestBundle(
            slug=spec.slug,
            test_filename=filename,
            test_source=test_source,
            fail_to_pass_ids=fail_to_pass_ids,
            relevant_pass_to_pass_files=relevant_files,
            pass_to_pass_ids=pass_to_pass_ids,
            generator_mode="deterministic_black_box",
            provenance=prov,
        )
