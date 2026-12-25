"""Side-effect probes: dry-run-wrote and name-escapes, against real processes and the tree differ."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from conftest import cli_cmd

from argprobe import sidefx
from argprobe.model import Change
from argprobe.runner import Runner

FAST = ("--timeout", "5")


def findings(data: dict) -> dict[tuple[str, str], dict]:
    return {(f["rule"], " ".join(f["command"])): f for f in data["findings"]}


def test_effects_cli_planted_defects(probe_json) -> None:
    code, data = probe_json(*FAST, target=cli_cmd("effects_cli"))
    got = findings(data)
    assert code == 1
    assert ("dry-run-wrote", "stage") in got
    assert "state.json" in got[("dry-run-wrote", "stage")]["detail"]
    assert got[("dry-run-wrote", "stage")]["severity"] == "error"
    assert not any(k[1] == "preview" for k in got), "an honest --dry-run must not be reported"
    assert not any(k[1] == "template-safe" for k in got)


def test_name_escape_needs_a_file_to_compare(probe_json) -> None:
    # `template` writes default.yaml, so the benign name lands in templates/ and ../ lands above it.
    code, data = probe_json(*FAST, target=cli_cmd("effects_cli"))
    got = findings(data)
    esc = got[("name-escapes", "template")]
    assert esc["severity"] == "warn" and esc["option"] == "--name"
    assert "argprobe-escape" in esc["detail"] and "templates/" in esc["detail"]
    assert esc["fingerprint"] == "name-escapes|template|--name|../argprobe-escape"
    # `a/b` is a FileNotFoundError traceback in the same command
    assert ("crash", "template") in got


def test_strict_twin_is_clean(probe_json, monkeypatch) -> None:
    monkeypatch.setenv("EFFECTS_CLI_STRICT", "1")
    code, data = probe_json(*FAST, target=cli_cmd("effects_cli"))
    got = findings(data)
    assert not any(r in ("dry-run-wrote", "name-escapes") for r, _ in got), got


def test_no_side_effects_switch(probe_json) -> None:
    code, data = probe_json(*FAST, "--no-side-effects", target=cli_cmd("effects_cli"))
    assert not any(f["rule"] in ("dry-run-wrote", "name-escapes") for f in data["findings"])


def test_real_home_still_watches_cwd(probe_json) -> None:
    code, data = probe_json(*FAST, "--real-home", "--only", "stage", target=cli_cmd("effects_cli"))
    assert ("dry-run-wrote", "stage") in findings(data)


def test_plan_lists_effect_probes(probe) -> None:
    code, out, _ = probe(*FAST, "--plan", target=cli_cmd("effects_cli"))
    assert code == 0
    assert "--dry-run" in out and "../argprobe-escape" in out


@pytest.mark.skipif(sys.platform == "win32", reason="replay lines are POSIX-quoted shell commands")
def test_replay_of_the_dry_run_finding_reproduces_it(probe_json, tmp_path: Path) -> None:
    import subprocess

    _, data = probe_json(*FAST, target=cli_cmd("effects_cli"))
    f = findings(data)[("dry-run-wrote", "stage")]
    subprocess.run(f["replay"], shell=True, cwd=tmp_path, check=True, capture_output=True)  # noqa: S602
    assert (tmp_path / "state.json").exists()


# --- the differ itself -------------------------------------------------------------------------


def test_snapshot_diff_created_modified_deleted(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("a")
    (tmp_path / "gone.txt").write_text("a")
    (tmp_path / "edit.txt").write_text("aaa")
    before = sidefx.snapshot(tmp_path)
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "edit.txt").write_text("bbb")  # same size, different bytes
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "x.json").write_text("{}")
    got = {(c.path, c.how) for c in sidefx.diff(before, sidefx.snapshot(tmp_path))}
    assert got == {("gone.txt", "deleted"), ("edit.txt", "modified"), ("new", "created"), ("new/x.json", "created")}


def test_benign_paths_are_not_meaningful() -> None:
    changes = [
        Change("home/.cache/tool/index", "created"),
        Change("cwd/__pycache__/m.cpython-312.pyc", "created"),
        Change("cwd/state.json", "created"),
    ]
    assert [c.path for c in sidefx.meaningful(changes)] == ["cwd/state.json"]


def test_traced_runs_do_not_see_each_other(tmp_path: Path) -> None:
    r = Runner(tmp_path)
    code = "import sys; open('f-'+sys.argv[1],'w').write('x')"
    _, a = r.run_traced((sys.executable, "-c", code, "1"))
    _, b = r.run_traced((sys.executable, "-c", code, "2"))
    assert [c.path for c in a] == ["cwd/f-1"] and [c.path for c in b] == ["cwd/f-2"]
