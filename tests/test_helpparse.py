"""Help parsing on help text captured from real CLIs (tests/fixtures/help/*.txt) plus small
hand-written layouts for styles we had no binary for (marked "synthetic")."""

from __future__ import annotations

from conftest import help_text

from argprobe.helpparse import detect_style, parse_help, parse_subcommands, required_from_usage


def opts(name: str):
    return {o.name: o for o in parse_help(help_text(name)).options}


def test_gh_cobra_leaf() -> None:
    spec = parse_help(help_text("gh_issue_list"))
    o = {x.name: x for x in spec.options}
    assert spec.style == "cobra"
    assert spec.subcommands == []
    assert o["--limit"].kind == "int" and o["--limit"].flags == ("-L", "--limit")
    assert o["--state"].kind == "choice" and o["--state"].choices == ("open", "closed", "all")
    assert o["--web"].kind == "flag"
    assert o["--repo"].kind == "string" and o["--repo"].metavar == "[HOST/]OWNER/REPO"
    assert "--help" not in o
    # Example lines ("$ gh issue list --label ...") are not options.
    assert len(spec.options) == 14


def test_gh_root_subcommands_skip_aliases_and_completion() -> None:
    subs = parse_help(help_text("gh_root")).subcommands
    assert {"issue", "pr", "api", "repo", "status"} <= set(subs)
    assert "completion" not in subs and "co" not in subs and "help" not in subs


def test_uv_clap() -> None:
    spec = parse_help(help_text("uv_root"))
    assert spec.style == "clap"
    assert "venv" in spec.subcommands and "pip" in spec.subcommands and "help" not in spec.subcommands
    o = {x.name: x for x in spec.options}
    assert o["--color"].choices == ("auto", "always", "never")
    assert o["--config-file"].kind == "path"
    assert o["--quiet"].kind == "flag"  # `-q, --quiet...`


def test_uv_choices_on_a_continuation_line() -> None:
    o = opts("uv_venv")
    assert o["--index-strategy"].choices == ("first-index", "unsafe-first-match", "unsafe-best-match")
    assert o["--link-mode"].choices == ("clone", "copy", "hardlink", "symlink")
    assert o["--prompt"].kind == "string"


def test_pip_optparse_kinds() -> None:
    spec = parse_help(help_text("pip_list"))
    o = {x.name: x for x in spec.options}
    assert spec.style == "optparse"
    assert o["--path"].kind == "path"
    assert o["--timeout"].kind == "float" and not o["--timeout"].inferred  # <sec>
    assert o["--retries"].kind == "int" and o["--retries"].inferred  # <retries>: by name
    assert o["--format"].kind == "string"


def test_mypy_argparse() -> None:
    spec = parse_help(help_text("mypy"))
    o = {x.name: x for x in spec.options}
    assert spec.style == "argparse"
    assert o["--follow-imports"].choices == ("normal", "silent", "skip", "error")
    assert o["--num-workers"].kind == "int" and o["--num-workers"].inferred
    assert not any(x.required for x in spec.options)
    # A bullet line "- https://..." in the description is not an option.
    assert all(x.name.startswith("-") and not x.name.startswith("- ") for x in spec.options)


def test_required_from_usage() -> None:
    assert required_from_usage("usage: prog [-h] --out FILE [--x X] {a,b} ...\n") == {"--out"}
    assert required_from_usage("Usage: tool [OPTIONS] --name <NAME>\n") == {"--name"}
    assert required_from_usage("usage: prog [-h] (--a | --b)\n") == set()
    assert required_from_usage("usage: prog [-h] [--x X]\n            --late LATE\n") == {"--late"}


def test_click_layout_and_required_marker_synthetic() -> None:
    text = """Usage: notes search [OPTIONS]

  Search notes.

Options:
  --count INTEGER RANGE     How many.  [x>=1]
  --state [open|closed]     Filter by state.
  --token TEXT              API token.  [required]
  --help                    Show this message and exit.
"""
    spec = parse_help(text)
    o = {x.name: x for x in spec.options}
    assert spec.style == "click"
    assert o["--count"].kind == "int"
    assert o["--state"].choices == ("open", "closed")
    assert o["--token"].required


def test_commander_layout_synthetic() -> None:
    text = """Usage: serve [options] <dir>

Options:
  -p, --port <number>   port to listen on
  --mode <mode>         run mode (choices: "dev", "prod")
  -h, --help            display help for command

Commands:
  build [options] <dir>  build the site
  help [command]         display help for command
"""
    spec = parse_help(text)
    o = {x.name: x for x in spec.options}
    assert spec.style == "commander"
    assert o["--port"].kind == "float"  # <number>
    assert o["--mode"].choices == ("dev", "prod")
    assert spec.subcommands == ["build"]


def test_typer_rich_box_synthetic() -> None:
    text = """ Usage: app [OPTIONS]

╭─ Options ────────────────────────────────────────╮
│ --count         INTEGER  How many [default: 1]     │
│ --name          TEXT     Who                       │
│ --help                   Show this message and exit.│
╰──────────────────────────────────────────────────╯
"""
    o = {x.name: x for x in parse_help(text).options}
    assert o["--count"].kind == "int"
    assert o["--name"].kind == "string"


def test_equals_metavar_and_short_only() -> None:
    text = "Options:\n  --color[=WHEN]   colorize\n  -n NUM           lines\n"
    o = {x.name: x for x in parse_help(text).options}
    assert o["--color"].equals and o["--color"].metavar == "WHEN"
    assert o["-n"].kind == "int" and o["-n"].long is None


def test_argparse_subparsers_and_style() -> None:
    text = "usage: app [-h] {sync,list} ...\n\npositional arguments:\n  {sync,list}\n    sync    s\n    list    l\n\noptions:\n  -h, --help  show this help message and exit\n"
    assert parse_subcommands(text) == ["sync", "list"]
    assert detect_style(text) == "argparse"


def test_garbage_in_nothing_out() -> None:
    spec = parse_help("no options here\n- a bullet\n$ cmd --flag\n")
    assert spec.options == [] and spec.subcommands == []
