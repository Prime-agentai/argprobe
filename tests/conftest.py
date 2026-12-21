from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from argprobe.cli import main

HERE = Path(__file__).parent
CLIS = HERE / "clis"
HELP = HERE / "fixtures" / "help"


def cli_cmd(name: str) -> list[str]:
    return [sys.executable, str(CLIS / f"{name}.py")]


def help_text(name: str) -> str:
    return (HELP / f"{name}.txt").read_text(encoding="utf-8")


@pytest.fixture
def probe(capsys: pytest.CaptureFixture[str]):
    """Run argprobe in-process; return (exit code, stdout, stderr)."""

    def run(*own: str, target: list[str]) -> tuple[int, str, str]:
        try:
            code = main([*own, "--", *target])
        except SystemExit as exc:  # argparse usage errors
            code = int(exc.code or 0)
        out, err = capsys.readouterr()
        return code, out, err

    return run


@pytest.fixture
def probe_json(probe):
    def run(*own: str, target: list[str]) -> tuple[int, dict]:
        code, out, err = probe("--json", *own, target=target)
        return code, json.loads(out)

    return run
