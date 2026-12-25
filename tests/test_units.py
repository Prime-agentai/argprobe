from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from argprobe import baseline, classify
from argprobe.model import CommandSpec, Finding, Option
from argprobe.probes import UNKNOWN_FLAG, _value_argv, make_typo, plan_command
from argprobe.rules import RULES, at_least, fix_hint, severity_for
from argprobe.runner import Runner

PY_TB = 'Traceback (most recent call last):\n  File "x.py", line 3, in <module>\nValueError: bad int\n'
RUST = "thread 'main' panicked at src/main.rs:4:5:\ncalled `Result::unwrap()` on an `Err` value\nnote: run with RUST_BACKTRACE=1\n"
GO = "panic: runtime error: index out of range [1] with length 1\n\ngoroutine 1 [running]:\nmain.main()\n"
NODE = "TypeError: Cannot read properties of undefined\n    at main (/app/cli.js:3:9)\n    at Object.<anonymous> (/app/cli.js:9:1)\n"
JAVA = 'Exception in thread "main" java.lang.NumberFormatException: For input string: "abc"\n\tat Main.main(Main.java:3)\n'


@pytest.mark.parametrize(
    "out,code,kind,summary",
    [
        (PY_TB, 1, "python", "ValueError: bad int"),
        (RUST, 101, "rust", "panicked at"),
        (GO, 2, "go", "panic: runtime error"),
        (NODE, 1, "node", "TypeError: Cannot read"),
        (JAVA, 1, "java", "Exception in thread"),
        ("", -11, "SIGSEGV", "killed by SIGSEGV"),
    ],
)
def test_crash_detection(out: str, code: int, kind: str, summary: str) -> None:
    assert classify.crash_kind(out, code) == kind
    assert summary in classify.crash_summary(out, kind)


def test_usage_errors_are_not_crashes() -> None:
    out = "usage: x [-h] [--n N]\nx: error: argument --n: invalid int value: 'abc'\n"
    assert classify.crash_kind(out, 2) is None
    assert classify.crash_kind("Error: unknown flag: --nope\n", 1) is None


def test_looks_like_help_and_names_token() -> None:
    help_text = "Tool does things.\n\nOptions:\n  --a  first\n  --b  second\n"
    assert classify.looks_like_help(help_text + "\n", help_text)
    assert classify.looks_like_help("usage: x [-h]\n", "")
    assert not classify.looks_like_help('[{"id": 1}]\n', help_text)
    assert classify.names_token("error: unknown option '--argprobe-no-such-flag'", UNKNOWN_FLAG)
    assert classify.names_token("Unknown argument: argprobe-no-such-flag", UNKNOWN_FLAG)
    assert not classify.names_token("error: bad input", UNKNOWN_FLAG)


def test_make_typo_avoids_real_flags_and_prefixes() -> None:
    assert make_typo("--query", {"--query"}) == "--queery"
    t = make_typo("--limit", {"--limit", "--limmit"})
    assert t is not None and t not in {"--limit", "--limmit"}
    assert make_typo("--ab", {"--ab"}) is None
    # never a prefix of a real flag (argparse abbreviations would accept it)
    assert not any(e.startswith(make_typo("--fo", {"--fo", "--foo"}) or "x") for e in {"--fo", "--foo"})


def test_value_argv_forms() -> None:
    assert _value_argv(Option(("--n",), "N", "int"), "-1") == ("--n", "-1")
    assert _value_argv(Option(("--color",), "WHEN", "choice", ("a", "b"), equals=True), "x") == ("--color=x",)
    assert _value_argv(Option(("-n",), "NUM", "int"), "abc") == ("-n", "abc")
    assert _value_argv(Option(("-n",), "NUM", "int"), "-1") is None


def test_plan_command_shapes() -> None:
    spec = CommandSpec(
        path=("search",),
        options=[
            Option(("--limit",), "N", "int"),
            Option(("--name",), "NAME", "string"),
            Option(("--mode",), "{a,b}", "choice", ("a", "b")),
            Option(("--config",), "FILE", "path"),
            Option(("--out",), "FILE", "path"),
            Option(("--offset",), "N", "int"),
        ],
    )
    probes = plan_command(spec, ("cli",), ("x",), typos=2, effects=False)
    argvs = [p.argv for p in probes]
    assert argvs[0] == ("cli", "search", "x")
    assert argvs[1] == ("cli", "search", UNKNOWN_FLAG, "x")
    assert sum(p.kind == "typo" for p in probes) == 2
    assert ("cli", "search", "--limit", "-1", "x") in argvs  # numeric name: negative probed
    assert ("cli", "search", "--offset", "-1", "x") not in argvs  # offset may be negative
    assert ("cli", "search", "--config", "argprobe-missing/nope.json", "x") in argvs
    assert not any("--out" in a and "argprobe-missing/nope.json" in a for a in argvs)  # output path
    assert ("cli", "search", "--mode", "argprobe-not-a-choice", "x") in argvs
    assert not any(a[2] == "--name" for a in argvs if len(a) > 3)


def test_rules_table() -> None:
    assert severity_for("non-number-accepted", inferred=True) == "warn"
    assert severity_for("crash", inferred=False) == "error"
    assert at_least("error", "warn") and not at_least("info", "warn") and not at_least("error", "never")
    assert fix_hint("invalid-choice-accepted", "click") == "use type=click.Choice([...])"
    assert fix_hint("crash", "cobra")  # falls back to the generic hint
    for r in RULES.values():
        assert r.fix.get("generic") or len(r.fix) >= 2, r.id


def test_runner_timeout_and_launch_error(tmp_path: Path) -> None:
    r = Runner(tmp_path, timeout=1.0)
    slow = r.run((sys.executable, "-c", "import time; time.sleep(30)"))
    assert slow.timed_out and slow.code is None and slow.seconds < 10
    missing = r.run(("argprobe-definitely-not-a-command",))
    assert missing.launch_error and missing.code is None
    stdin = r.run((sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"))
    assert stdin.out.strip() == "''"


def test_runner_isolates_home_and_maps_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "src" / "show.py"
    script.parent.mkdir()
    script.write_text("import os, json; print(json.dumps([os.environ['HOME'], os.getcwd()]))\n")
    monkeypatch.chdir(tmp_path)
    r = Runner(tmp_path / "scratch", timeout=10)
    r.map_paths((sys.executable, "src/show.py"))
    home, cwd = json.loads(r.run((sys.executable, "src/show.py")).out)
    assert home != os.path.expanduser("~") and "scratch" in home
    assert Path(cwd).resolve() == (tmp_path / "scratch" / "cwd").resolve()
    real = Runner(tmp_path / "scratch2", isolate_home=False)
    assert real.env.get("HOME") == os.environ.get("HOME")


def test_baseline_roundtrip_and_errors(tmp_path: Path) -> None:
    f1 = Finding("crash", "error", ("a",), ("x", "a"), "--n", "abc", "d", 1)
    f2 = Finding("hang", "error", ("a",), ("x", "a"), "--n", "-1", "d", None)
    path = tmp_path / "b.json"
    baseline.save(path, [f1])
    known = baseline.load(path)
    fresh, suppressed = baseline.split([f1, f2], known)
    assert fresh == [f2] and suppressed == 1
    bad = tmp_path / "bad.json"
    bad.write_text('{"format": 2, "known": []}')
    with pytest.raises(baseline.BaselineError):
        baseline.load(bad)
    bad.write_text("not json")
    with pytest.raises(baseline.BaselineError):
        baseline.load(bad)
    with pytest.raises(baseline.BaselineError):
        baseline.load(tmp_path / "missing.json")


def test_options_set_by_fill_are_probed_after_it() -> None:
    spec = CommandSpec(path=("gate",), options=[Option(("--max",), "MAX", "float"), Option(("--age",), "N", "int")])
    argvs = [p.argv for p in plan_command(spec, ("wm",), ("--max", "80"), typos=2)]
    assert ("wm", "gate", "--max", "80", "--max", "nan") in argvs
    assert ("wm", "gate", "--age", "nan", "--max", "80") in argvs
    assert not any(a[2:4] == ("--max", "nan") for a in argvs)
    behind_dashes = [p.argv for p in plan_command(spec, ("wm",), ("--max", "80", "--", "x"), typos=2)]
    assert not any("nan" in a and a.index("--max") != 2 for a in behind_dashes if "--max" in a[2:3])
    assert not any(a[-1] == "nan" for a in behind_dashes)


def test_environment_failures_are_never_verdicts() -> None:
    # Real gh output when not logged in, locally and inside GitHub Actions (CI run 50751751543).
    local = "To get started with GitHub CLI, please run:  gh auth login\nAlternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token.\n"
    actions = "gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN environment variable. Example:\n  env:\n    GH_TOKEN: ${{ github.token }}\n"
    git = "fatal: not a git repository (or any of the parent directories): .git\n"
    for out in (local, actions, git):
        assert classify.looks_like_failure(out), out
    assert not classify.looks_like_failure("windowmeter gate: 5-hour window unknown (no sample; --max-age 15m)\n")
    assert not classify.looks_like_failure("FAIL 0e5a3c1d: 3 cache break(s), extra $1.03\n")


def test_branch_style_names_are_not_numbers() -> None:
    from argprobe.helpparse import parse_help

    o = {x.name: x for x in parse_help("Options:\n  -H, --head string   Filter by head branch\n  --tail TAIL   x\n").options}
    assert o["--head"].kind == "string" and o["--tail"].kind == "string"


def test_time_like_options_get_date_probes_and_crash_only_values() -> None:
    spec = CommandSpec(
        path=("report",),
        options=[
            Option(("--since",), "SINCE", "string"),
            Option(("--before",), "TEXT", "string"),
            Option(("--project",), "NAME", "string"),
            Option(("--since-id",), "N", "int"),
        ],
    )
    probes = plan_command(spec, ("cli",), (), typos=0)
    rules = {(p.option.name, p.value): p.rule for p in probes if p.kind == "value" and p.option}
    assert rules[("--since", "argprobe-not-a-date")] == "bad-date-accepted"
    assert rules[("--since", "99999999999d")] is None  # crash-only: accepting it is not a finding
    assert rules[("--before", "0d")] is None
    assert not any(name == "--project" for name, _ in rules)
    assert not any(name == "--since-id" and v == "argprobe-not-a-date" for name, v in rules)
    firm = next(p for p in probes if p.value == "argprobe-not-a-date" and p.option and p.option.name == "--since")
    soft = next(p for p in probes if p.value == "argprobe-not-a-date" and p.option and p.option.name == "--before")
    assert not firm.option.inferred and soft.option.inferred  # type: ignore[union-attr]


def test_order_probe_puts_the_shared_option_before_the_subcommand() -> None:
    root = CommandSpec(path=(), options=[Option(("--root",), "PATH", "path"), Option(("--quiet",))])
    sub = CommandSpec(path=("status",), options=[Option(("--root",), "PATH", "path"), Option(("--verbose",))])
    probes = plan_command(sub, ("cli",), ("--x",), typos=0, ancestors={(): root})
    order = [p for p in probes if p.kind == "order"]
    assert [p.argv for p in order] == [("cli", "--root", "argprobe-missing/nope.json", "status", "--x")]
    # nothing to compare against without an ancestor that declares the option, or when --fill sets it
    assert not [p for p in plan_command(sub, ("cli",), (), typos=0, ancestors={}) if p.kind == "order"]
    assert not [p for p in plan_command(sub, ("cli",), ("--root", "d"), typos=0, ancestors={(): root}) if p.kind == "order"]


def test_plan_command_effect_probes() -> None:
    spec = CommandSpec(
        path=("save",),
        options=[
            Option(("--dry-run",), "", "flag"),
            Option(("--name",), "NAME", "string"),
            Option(("--out",), "FILE", "path"),
            Option(("--note",), "TEXT", "string"),
        ],
    )
    effects = [p for p in plan_command(spec, ("cli",), (), typos=0) if p.kind == "effect"]
    assert [p.rule for p in effects] == ["dry-run-wrote", "name-benign", "name-escapes", "name-slash"]
    assert effects[0].argv == ("cli", "save", "--dry-run")
    assert effects[2].argv == ("cli", "save", "--name", "../argprobe-escape")
    # --fill keeps working: a dry run that needs a positional gets it
    filled = plan_command(spec, ("cli",), ("x",), typos=0)
    assert ("cli", "save", "--dry-run", "x") in [p.argv for p in filled]


def test_map_paths_leaves_module_and_directory_words_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "eventwake").mkdir()  # a checkout folder that shares its name with the module
    (tmp_path / "tool.py").write_text("")
    (tmp_path / "pkg").mkdir()
    monkeypatch.chdir(tmp_path)
    r = Runner(tmp_path / "scratch")
    r.map_paths(("python3", "-m", "eventwake", "tool.py", "pkg/x", "eventwake"))
    assert r.path_map == {"tool.py": str(tmp_path / "tool.py")}  # file mapped; module, bare dir word, missing path not
    r.map_paths(("python3", "-m", "eventwake", "./pkg"))
    assert r.path_map["./pkg"] == str((tmp_path / "pkg").resolve()) or r.path_map["./pkg"].endswith("pkg")
