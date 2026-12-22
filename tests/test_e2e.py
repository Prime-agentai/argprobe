"""End to end: argprobe against real processes (the fixture CLIs in tests/clis/)."""

from __future__ import annotations

import importlib.util
import json
import shlex
import sys
from pathlib import Path

import pytest
from conftest import cli_cmd

FAST = ("--timeout", "3")

SLOPPY_EXPECTED = {
    ("crash", "export", "--retries"),
    ("crash", "export", "--ratio"),
    ("crash", "search", "--limit"),
    ("hang", "export", "--retries"),
    ("required-not-enforced", "export", "--out"),
    ("unknown-flag-accepted", "export", None),
    ("unknown-flag-accepted", "search", None),
    ("unknown-flag-accepted", "status", None),
    ("invalid-choice-accepted", "search", "--state"),
    ("missing-file-accepted", "export", "--config"),
    ("non-finite-accepted", "export", "--ratio"),
    ("negative-accepted", "search", "--limit"),
}


def keyset(data: dict) -> set[tuple[str, str, str | None]]:
    return {(f["rule"], " ".join(f["command"]), f["option"]) for f in data["findings"]}


def test_sloppy_cli_every_planted_defect_and_nothing_else(probe_json) -> None:
    code, data = probe_json(*FAST, target=cli_cmd("sloppy_cli"))
    assert code == 1
    assert keyset(data) == SLOPPY_EXPECTED
    assert data["summary"]["error"] == 9
    by = {(f["rule"], f["option"]): f for f in data["findings"]}
    assert "also crashes on: nan, 1e999" in by[("crash", "--limit")]["detail"]
    assert by[("hang", "--retries")]["value"] == "-1"
    # every finding replays as the exact command that showed it
    for f in data["findings"]:
        assert f["replay"].startswith(sys.executable) or f["replay"].startswith("'")
        assert f["fingerprint"].startswith(f["rule"] + "|")


def test_strict_cli_is_clean_and_conclusive(probe_json) -> None:
    code, data = probe_json(*FAST, "--fill", "export=--out x.json", target=cli_cmd("strict_cli"))
    assert code == 0, data["findings"]
    assert data["findings"] == []
    cmds = {" ".join(c["path"]): c for c in data["commands"]}
    assert set(cmds) == {"", "search", "export", "status"}
    assert cmds["export"]["baseline"] == "accepted" and cmds["export"]["masked"] == 0
    assert data["probes"] >= 25


def test_strict_cli_without_fill_says_coverage_is_masked(probe) -> None:
    code, out, _ = probe(*FAST, target=cli_cmd("strict_cli"))
    assert code == 0
    assert "export" in out and "--fill 'export=...'" in out


@pytest.mark.skipif(importlib.util.find_spec("click") is None, reason="click not installed")
def test_click_cli_lax_option_only(probe_json) -> None:
    code, data = probe_json(*FAST, target=cli_cmd("click_cli"))
    rules = {(f["rule"], f["option"], f["severity"]) for f in data["findings"]}
    assert ("non-number-accepted", "--limit", "warn") in rules  # kind inferred from the name
    assert not any(opt in ("--count", "--state", "--config") for _, opt, _ in rules)
    assert code == 0  # only warn/info: the default --fail-on error passes
    code, _ = probe_json(*FAST, "--fail-on", "warn", target=cli_cmd("click_cli"))
    assert code == 1


def test_risky_leaf_skipped_unless_asked(probe_json, tmp_path: Path) -> None:
    code, data = probe_json(*FAST, "--cwd", str(tmp_path), target=cli_cmd("risky_cli"))
    cmds = {" ".join(c["path"]): c for c in data["commands"]}
    assert cmds["delete"]["skipped"] and "--only 'delete'" in cmds["delete"]["skipped"]
    assert cmds["list"]["skipped"] is None
    assert not (tmp_path / "deleted.marker").exists()
    code, data = probe_json(*FAST, "--cwd", str(tmp_path), "--include-risky", target=cli_cmd("risky_cli"))
    assert {" ".join(c["path"]): c for c in data["commands"]}["delete"]["skipped"] is None


def test_only_and_skip(probe_json) -> None:
    _, data = probe_json(*FAST, "--only", "search", target=cli_cmd("sloppy_cli"))
    assert {" ".join(c["path"]) for c in data["commands"]} == {"search"}
    _, data = probe_json(*FAST, "--skip", "export", target=cli_cmd("sloppy_cli"))
    skipped = {" ".join(c["path"]) for c in data["commands"] if c["skipped"]}
    assert skipped == {"export"}
    assert not any(f["command"] == ["export"] for f in data["findings"])


def test_plan_runs_nothing_but_help(probe_json) -> None:
    code, data = probe_json("--plan", target=cli_cmd("sloppy_cli"))
    assert code == 0 and data["findings"] == []
    assert data["runs"] == 4  # one --help per command
    assert any(p["argv"][-2:] == ["--retries", "-1"] for p in data["planned"])


def test_baseline_write_then_gate(probe, tmp_path: Path) -> None:
    b = tmp_path / ".argprobe.json"
    code, _, err = probe(*FAST, "--write-baseline", str(b), target=cli_cmd("sloppy_cli"))
    assert code == 0 and "wrote 13 finding(s)" in err
    assert len(json.loads(b.read_text())["known"]) == 13
    code, out, _ = probe(*FAST, "--baseline", str(b), target=cli_cmd("sloppy_cli"))
    assert code == 0 and "13 known finding(s) suppressed" in out
    b.write_text("{}")
    code, _, err = probe(*FAST, "--baseline", str(b), target=cli_cmd("sloppy_cli"))
    assert code == 2 and "not an argprobe baseline" in err


def test_ignore_and_markdown(probe) -> None:
    code, out, _ = probe(*FAST, "--format", "markdown", "--ignore", "unknown-flag-accepted", target=cli_cmd("sloppy_cli"))
    assert code == 1
    assert out.startswith("### argprobe:") and "| Severity | Rule | Replay | What happened |" in out
    assert "unknown-flag-accepted" not in out


def test_cannot_probe_is_exit_2_not_a_pass(probe) -> None:
    code, _, err = probe(target=["argprobe-definitely-not-a-command"])
    assert code == 2 and "cannot run" in err
    code, _, err = probe(target=[sys.executable, "-c", "import sys; sys.exit(3)"])
    assert code == 2 and "exited 3" in err


@pytest.mark.parametrize(
    "own",
    [["--timeout", "nan"], ["--timeout", "0"], ["--jobs", "0"], ["--depth", "-1"], ["--fill", "noequals"], ["--ignore", "nope"], ["--format", "yaml"]],
)
def test_own_arguments_fail_loud(probe, own: list[str]) -> None:
    code, _, err = probe(*own, target=["true"])
    assert code == 2 and "error:" in err


def test_no_target_is_a_usage_error(probe) -> None:
    from argprobe.cli import main

    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_dogfood_argprobe_passes_its_own_probe(probe_json) -> None:
    src = str(Path(__file__).resolve().parents[1] / "src")
    target = [sys.executable, "-c", f"import sys; sys.path.insert(0, {src!r}); from argprobe.cli import main; sys.exit(main())"]
    fill = f".=--plan -- {shlex.quote(sys.executable)} -c pass"
    code, data = probe_json("--depth", "0", "--fill", fill, target=target)
    assert code == 0, data["findings"]
    assert data["commands"][0]["baseline"] == "accepted"
    assert data["probes"] >= 20


def test_gate_style_nonzero_verdict_is_a_baseline(probe_json) -> None:
    code, data = probe_json(*FAST, target=cli_cmd("gate_cli"))
    assert data["commands"][0]["baseline"] == "verdict"
    got = {(f["rule"], f["option"], f["value"]) for f in data["findings"]}
    assert ("non-finite-accepted", "--max", "nan") in got and ("non-finite-accepted", "--max", "inf") in got
    assert not any(f["option"] == "--window" for f in data["findings"])
    assert not any(f["rule"] == "unknown-flag-accepted" for f in data["findings"])
    detail = next(f["detail"] for f in data["findings"] if f["value"] == "nan")
    assert detail.startswith("exit 3:")


ORDER_EXPECTED = {
    ("crash", "report", "--since"),
    ("bad-date-accepted", "report", "--since"),
    ("flag-order-ignored", "report", "--root"),
}


def test_order_cli_finds_flag_order_and_date_defects(probe_json) -> None:
    code, data = probe_json(*FAST, target=cli_cmd("order_cli"))
    assert code == 1
    assert keyset(data) == ORDER_EXPECTED
    by = {f["rule"]: f for f in data["findings"]}
    # the before-the-subcommand form is the replay, so the finding reproduces by itself
    argv = by["flag-order-ignored"]["argv"]
    assert argv.index("--root") < argv.index("report")
    assert by["crash"]["value"] == "0d"
    assert by["bad-date-accepted"]["severity"] == "warn"  # metavar SINCE makes the guess firm


def test_order_cli_fixed_is_clean(probe_json, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORDER_CLI_STRICT", "1")
    code, data = probe_json(*FAST, target=cli_cmd("order_cli"))
    assert code == 0 and data["findings"] == []
    assert data["probes"] >= 15
