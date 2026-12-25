"""argprobe command line. Exit codes: 0 clean, 1 findings at --fail-on or worse, 2 cannot probe."""

from __future__ import annotations

import argparse
import math
import os
import shlex
import sys
import tempfile
from pathlib import Path

from . import __version__, baseline, report
from .probes import Settings, probe_cli
from .rules import RULES, at_least
from .runner import Runner

EPILOG = """examples:
  argprobe -- mycli                       probe mycli and its subcommands
  argprobe --only 'issue list' -- gh      probe one subcommand
  argprobe --fill 'search=hello' -- mycli give `mycli search` the arguments it needs
  argprobe --json -- mycli > report.json  machine-readable report
  argprobe --write-baseline .argprobe.json -- mycli   accept today's findings ...
  argprobe --baseline .argprobe.json -- mycli         ... and fail only on new ones

argprobe RUNS the target command once per probe (stdin closed, scratch cwd and HOME,
timeout). Leaf commands named like delete/push/deploy are skipped unless you ask for them.
"""


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {value}")
    return value


def _non_negative_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {text!r}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more, got {value}")
    return value


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected seconds, got {text!r}") from None
    if not math.isfinite(value) or value <= 0 or value > 3600:
        raise argparse.ArgumentTypeError(f"must be between 0 and 3600 seconds, got {text!r}")
    return value


def _path_words(text: str) -> tuple[str, ...]:
    words = tuple(text.split())
    return () if words in ((), (".",)) else words


def _fill(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if "=" not in text:
        raise argparse.ArgumentTypeError(f"expected SUBCOMMAND=ARGS (use '.=ARGS' for the root), got {text!r}")
    path, args = text.split("=", 1)
    try:
        return _path_words(path), tuple(shlex.split(args))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"cannot split {args!r}: {exc}") from None


def _rule(text: str) -> str:
    if text not in RULES:
        raise argparse.ArgumentTypeError(f"unknown rule {text!r}; see --list-rules")
    return text


def _existing_dir(text: str) -> Path:
    p = Path(text)
    if not p.is_dir():
        raise argparse.ArgumentTypeError(f"not a directory: {text}")
    return p


def _existing_file(text: str) -> Path:
    p = Path(text)
    if not p.is_file():
        raise argparse.ArgumentTypeError(f"no such file: {text}")
    return p


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="argprobe",
        usage="argprobe [options] -- COMMAND [ARGS ...]",
        description="Black-box check that a CLI rejects bad arguments loudly: unknown flags, "
        "typos, bad numbers, invalid choices, missing files, crashes and hangs.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    p.add_argument("--version", action="version", version=f"argprobe {__version__}")
    g = p.add_argument_group("what to probe")
    g.add_argument("--only", metavar="SUBCOMMAND", action="append", default=[], help="probe only this subcommand path, e.g. 'issue list' (repeatable; '.' = root)")
    g.add_argument("--skip", metavar="SUBCOMMAND", action="append", default=[], help="do not probe this subcommand path or anything under it (repeatable)")
    g.add_argument("--depth", type=_non_negative_int, default=2, metavar="N", help="subcommand levels to walk (default 2; 0 = root only)")
    g.add_argument("--max-commands", type=_positive_int, default=40, metavar="N", help="stop discovering after N commands (default 40)")
    g.add_argument("--max-probes", type=_positive_int, default=800, metavar="N", help="probe budget across all commands (default 800)")
    g.add_argument("--fill", type=_fill, action="append", default=[], metavar="SUBCOMMAND=ARGS", help="arguments appended to every probe of SUBCOMMAND so it can get past required positionals")
    g.add_argument("--include-risky", action="store_true", help="also probe leaf commands named like delete/push/deploy/install")
    r = p.add_argument_group("how to run it")
    r.add_argument("--timeout", type=_seconds, default=10.0, metavar="SECONDS", help="per-probe timeout (default 10)")
    r.add_argument("--jobs", type=_positive_int, default=4, metavar="N", help="probes run in parallel (default 4)")
    r.add_argument("--cwd", type=_existing_dir, metavar="DIR", help="run probes in DIR instead of an empty scratch directory")
    r.add_argument("--real-home", action="store_true", help="keep your HOME and XDG dirs (default: a scratch HOME, so ignored flags cannot rewrite your config)")
    r.add_argument("--no-side-effects", action="store_true", help="skip the probes that diff a scratch tree (--dry-run writes, names that escape their directory)")
    r.add_argument("--plan", action="store_true", help="read --help and print the probes without running them")
    o = p.add_argument_group("output and CI")
    o.add_argument("--format", choices=["text", "json", "markdown"], default="text", help="report format (default text)")
    o.add_argument("--json", action="store_const", const="json", dest="format", help="same as --format json")
    o.add_argument("--fail-on", choices=["error", "warn", "info", "never"], default="error", help="lowest severity that makes the exit code 1 (default error)")
    o.add_argument("--ignore", type=_rule, action="append", default=[], metavar="RULE", help="drop findings of this rule (repeatable)")
    o.add_argument("--baseline", type=_existing_file, metavar="FILE", help="suppress findings recorded in FILE; fail only on new ones")
    o.add_argument("--write-baseline", metavar="FILE", help="record every current finding in FILE and exit 0")
    o.add_argument("--no-color", action="store_true", help="plain text output (also honours NO_COLOR)")
    o.add_argument("--list-rules", action="store_true", help="print the rules and exit")
    return p


def _split_argv(argv: list[str]) -> tuple[list[str], list[str]]:
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1 :]
    return argv, []


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    own, target = _split_argv(raw)
    parser = build_parser()
    args = parser.parse_args(own)
    if args.list_rules:
        sys.stdout.write(report.rules_text())
        return 0
    if not target:
        parser.error("give the command to probe after --, e.g. argprobe -- mycli")
    if args.baseline and args.write_baseline:
        parser.error("--baseline and --write-baseline cannot be used together")
    known: set[str] = set()
    if args.baseline:
        try:
            known = baseline.load(args.baseline)
        except baseline.BaselineError as exc:
            parser.error(str(exc))

    settings = Settings(
        depth=args.depth,
        max_commands=args.max_commands,
        max_probes=args.max_probes,
        jobs=args.jobs,
        include_risky=args.include_risky,
        only=[_path_words(s) for s in args.only],
        skip=[_path_words(s) for s in args.skip if _path_words(s)],
        fill=dict(args.fill),
        plan_only=args.plan,
        side_effects=not args.no_side_effects and not args.cwd,
    )
    with tempfile.TemporaryDirectory(prefix="argprobe-") as tmp:
        runner = Runner(Path(tmp), timeout=args.timeout, isolate_home=not args.real_home)
        runner.map_paths(tuple(target))
        if args.cwd:
            runner.cwd = args.cwd.resolve()
        rep = probe_cli(tuple(target), runner, settings)

    if rep.launch_error:
        sys.stderr.write(report.to_text(rep))
        return 2
    rep.findings = [f for f in rep.findings if f.rule not in set(args.ignore)]
    if args.write_baseline:
        baseline.save(Path(args.write_baseline), rep.findings)
        sys.stderr.write(f"argprobe: wrote {len(rep.findings)} finding(s) to {args.write_baseline}\n")
        return 0
    rep.findings, suppressed = baseline.split(rep.findings, known)

    color = args.format == "text" and not args.no_color and "NO_COLOR" not in os.environ and sys.stdout.isatty()
    if args.format == "json":
        sys.stdout.write(report.to_json(rep, suppressed))
    elif args.format == "markdown":
        sys.stdout.write(report.to_markdown(rep, suppressed))
    else:
        sys.stdout.write(report.to_text(rep, suppressed, color=color))
    if args.plan:
        return 0
    if rep.probes == 0:
        sys.stderr.write("argprobe: nothing was probed (see the notes above); this is not a pass\n")
        return 2
    return 1 if any(at_least(f.severity, args.fail_on) for f in rep.findings) else 0
