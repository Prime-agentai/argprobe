"""Discover a CLI's commands from --help, generate probes, run them, judge the answers."""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace

from . import classify
from .helpparse import parse_help
from .model import Change, CommandSpec, Finding, Option, Run
from .rules import severity_for
from .runner import Runner
from .sidefx import meaningful, parent

UNKNOWN_FLAG = "--argprobe-no-such-flag"
BAD_CHOICE = "argprobe-not-a-choice"
# Exit codes that conventionally mean "you called me wrong" (argparse/click/bash use 2,
# sysexits EX_USAGE is 64): a plain run ending in one of these is never a verdict.
_USAGE_EXITS = (2, 64)

# Leaf commands with these names change state or start long-running work. Their --help is
# read, but they are not probed unless named with --only or allowed with --include-risky.
RISKY = frozenset(
    """delete del rm remove destroy drop purge reset uninstall wipe prune clean clear kill push
    publish deploy release send merge apply upgrade install update login logout auth revoke
    archive transfer close cancel serve server watch daemon start listen dev shell repl console
    exec edit open browse run init create new add sync rename move mv write set unset upload
    import restore rollback migrate commit tag checkout fork approve comment lock unlock enable
    disable rerun trigger invite ban"""
    .split()
)

_NOT_INPUT = re.compile(r"ignore|exclude|skip|deselect|cert|key|ca-?bundle", re.I)
_INPUT_WORDS = re.compile(r"config|input|manifest|settings|source|src|from|load|read|root|transcript|file|path", re.I)
_OUTPUT_WORDS = re.compile(r"out|dest|write|save|log|cache|report|target|junit|dump|export|tmp|temp|dir$", re.I)

_VALUE_PROBES: dict[str, list[tuple[str, str]]] = {
    "int": [("abc", "non-number-accepted"), ("nan", "non-finite-accepted"), ("1e999", "non-finite-accepted"), ("-1", "negative-accepted")],
    "float": [("abc", "non-number-accepted"), ("nan", "non-finite-accepted"), ("inf", "non-finite-accepted"), ("-1", "negative-accepted")],
    "duration": [("abc", "non-number-accepted")],
    "choice": [(BAD_CHOICE, "invalid-choice-accepted")],
}
_NEGATIVE_NAMES = re.compile(
    r"limit|count|max|min|jobs|workers|threads|retries|retry|depth|top|size|port|num|page|width|"
    r"height|lines|timeout|interval|delay|ttl|budget|batch|concurrency|attempts|wait|days|hours|"
    r"every|period|retention|keep|capacity|ms|secs?|minutes",
    re.I,
)


# String options that hold a point in time or an age ("--since 7d", "--before 2024-01-01").
# Matched on the long flag; a DATE/TIME/WHEN/DURATION metavar makes the guess firm.
_TIME_NAME = re.compile(
    r"^(since|until|before|after|older|newer|ago|date|within|duration|expir|valid-?(from|until)|"
    r"(start|end|from|to)-(date|time)|(created|updated|modified|pushed)-?(at|before|after|since)?$)",
    re.I,
)
_TIME_META = re.compile(r"date|time|when|duration|age|ago|period|interval|since", re.I)
# Values that crash naive date/duration parsers but are not necessarily wrong to accept.
_TIME_CRASH_ONLY = ("0d", "99999999999d", "9999-99-99")
_TIME_BAD = "argprobe-not-a-date"


# Side-effect probes. A preview flag must leave the tree alone; a name option must not pick the
# directory. Both are judged by diffing a private scratch tree around one run (Runner.run_traced).
_DRY_FLAGS = ("--dry-run", "--dryrun", "--dry_run", "--simulate", "--no-act", "--noop", "--no-op")
_NAME_OPTION = re.compile(r"^--(save|name|slug|label|profile|template|alias|filename|file-name|id)$", re.I)
NAME_OK = "argprobe-ok"
NAME_ESCAPE = "../argprobe-escape"
NAME_SLASH = "argprobe-a/b"


def _time_like(o: Option) -> bool:
    if o.kind != "string" or not o.long:
        return False
    return bool(_TIME_NAME.search(o.long.lstrip("-")))


@dataclass
class Settings:
    depth: int = 2
    max_commands: int = 40
    max_probes: int = 800
    typos_per_command: int = 2
    jobs: int = 4
    include_risky: bool = False
    only: list[tuple[str, ...]] = field(default_factory=list)
    skip: list[tuple[str, ...]] = field(default_factory=list)
    fill: dict[tuple[str, ...], tuple[str, ...]] = field(default_factory=dict)
    plan_only: bool = False
    side_effects: bool = True


@dataclass(frozen=True)
class Probe:
    path: tuple[str, ...]
    argv: tuple[str, ...]
    kind: str  # baseline | unknown | typo | value | order | effect
    option: Option | None = None
    value: str | None = None
    rule: str | None = None


@dataclass
class CommandResult:
    spec: CommandSpec
    baseline: str = "not-run"  # accepted | verdict | help | rejected | hang | crash | error | not-run
    baseline_code: int | None = None
    probes: int = 0
    masked: int = 0
    skipped: str | None = None


@dataclass
class Report:
    target: tuple[str, ...]
    commands: list[CommandResult]
    findings: list[Finding]
    probes: int
    runs: int
    seconds: float
    planned: list[Probe] = field(default_factory=list)
    truncated: bool = False
    launch_error: str | None = None


def make_typo(flag: str, existing: set[str]) -> str | None:
    name = flag[2:]
    letters = [i for i, c in enumerate(name) if c.isalpha()]
    if len(letters) < 3:
        return None
    mid = len(name) // 2
    order = sorted(letters, key=lambda i: (abs(i - mid), i))
    for i in order:
        cand = "--" + name[: i + 1] + name[i] + name[i + 1 :]
        if cand in existing or any(e.startswith(cand) for e in existing):
            continue
        return cand
    return None


def _sample(o: Option) -> str:
    return {"int": "1", "float": "1", "duration": "1s", "path": "argprobe-file"}.get(
        o.kind, o.choices[0] if o.choices else "argprobe"
    )


def _value_argv(o: Option, value: str) -> tuple[str, ...] | None:
    if o.long:
        if o.equals:
            return (f"{o.long}={value}",)
        return (o.long, value)
    if value.startswith("-"):
        return None  # `-n -1` and `-n=-1` mean different things to different parsers
    return (o.flags[0], value)


def _is_input_path(o: Option) -> bool:
    words = " ".join(o.flags) + " " + o.metavar
    return bool(_INPUT_WORDS.search(words)) and not _OUTPUT_WORDS.search(words) and not _NOT_INPUT.search(words)


def plan_command(
    spec: CommandSpec,
    target: tuple[str, ...],
    fill: tuple[str, ...],
    typos: int,
    ancestors: dict[tuple[str, ...], CommandSpec] | None = None,
    effects: bool = True,
) -> list[Probe]:
    base = target + spec.path
    probes = [
        Probe(spec.path, base + fill, "baseline"),
        Probe(spec.path, base + (UNKNOWN_FLAG,) + fill, "unknown", value=UNKNOWN_FLAG, rule="unknown-flag-accepted"),
    ]
    existing = spec.option_names()
    filled = {t.split("=", 1)[0] for t in fill if t.startswith("-") and t != "--"}

    def place(o: Option, probe_args: tuple[str, ...]) -> tuple[str, ...] | None:
        # Most parsers let the last occurrence of an option win, so an option that --fill
        # also sets is probed after the fill. Behind a literal `--` it would be a
        # positional, so such options are not probed at all.
        if filled & set(o.flags):
            return None if "--" in fill else base + fill + probe_args
        return base + probe_args + fill

    longs = [o for o in spec.options if o.long]
    longs.sort(key=lambda o: (not o.takes_value, o.long or ""))
    made = 0
    for o in longs:
        if made >= typos:
            break
        typo = make_typo(o.long or "", existing)
        if not typo or filled & set(o.flags):
            continue
        extra = (_sample(o),) if o.takes_value else ()
        probes.append(Probe(spec.path, base + (typo,) + extra + fill, "typo", o, typo, "typo-flag-accepted"))
        made += 1
    for o in spec.options:
        cases = list(_VALUE_PROBES.get(o.kind, []))
        if o.kind == "path" and _is_input_path(o):
            cases.append(("argprobe-missing/nope.json", "missing-file-accepted"))
        for value, rule in cases:
            if rule == "negative-accepted" and not _NEGATIVE_NAMES.search(o.name):
                continue
            argv = _value_argv(o, value)
            if argv is None:
                continue
            full = place(o, argv)
            if full is not None:
                probes.append(Probe(spec.path, full, "value", o, value, rule))
        if _time_like(o):
            firm = bool(_TIME_META.search(o.metavar))
            to = replace(o, inferred=not firm)
            timed: list[tuple[str, str | None]] = [(_TIME_BAD, "bad-date-accepted")]
            timed += [(v, None) for v in _TIME_CRASH_ONLY]
            for tvalue, trule in timed:
                targv = _value_argv(o, tvalue)
                tfull = place(o, targv) if targv else None
                if tfull is not None:
                    probes.append(Probe(spec.path, tfull, "value", to, tvalue, trule))
    probes.extend(_order_probes(spec, target, fill, filled, ancestors or {}))
    if effects:
        probes.extend(_effect_probes(spec, base, fill, filled))
    return probes


def _effect_probes(spec: CommandSpec, base: tuple[str, ...], fill: tuple[str, ...], filled: set[str]) -> list[Probe]:
    out: list[Probe] = []
    for o in spec.options:
        if o.kind == "flag" and o.long in _DRY_FLAGS and not filled & set(o.flags):
            out.append(Probe(spec.path, base + (o.long,) + fill, "effect", o, None, "dry-run-wrote"))
    for o in spec.options:
        if o.kind != "string" or not o.long or not _NAME_OPTION.match(o.long) or _is_input_path(o):
            continue
        place_after = bool(filled & set(o.flags))
        if place_after and "--" in fill:
            continue
        for value, rule in ((NAME_OK, "name-benign"), (NAME_ESCAPE, "name-escapes"), (NAME_SLASH, "name-slash")):
            argv = _value_argv(o, value)
            if argv is None:
                continue
            full = base + fill + argv if place_after else base + argv + fill
            out.append(Probe(spec.path, full, "effect", o, value, rule))
    return out


def _order_probes(
    spec: CommandSpec,
    target: tuple[str, ...],
    fill: tuple[str, ...],
    filled: set[str],
    ancestors: dict[tuple[str, ...], CommandSpec],
) -> list[Probe]:
    """For an option the command shares with an ancestor, the same bad value given BEFORE the
    subcommand. If the after-form is rejected and this one is not, the subcommand's own
    default silently overwrote it (the cachebreak 0.1.1 defect)."""
    out: list[Probe] = []
    own = {o.long: o for o in spec.options if o.long and o.takes_value}
    for depth in range(len(spec.path)):
        parent = ancestors.get(spec.path[:depth])
        if parent is None:
            continue
        for po in parent.options:
            o = own.get(po.long) if po.long else None
            if o is None or not po.takes_value or filled & set(o.flags):
                continue
            cases = list(_VALUE_PROBES.get(o.kind, []))
            if o.kind == "path" and _is_input_path(o):
                cases.append(("argprobe-missing/nope.json", "missing-file-accepted"))
            cases = [c for c in cases if c[1] != "negative-accepted"]
            if not cases:
                continue
            value = cases[0][0]
            argv = _value_argv(o, value)
            if argv is None:
                continue
            full = target + spec.path[:depth] + argv + spec.path[depth:] + fill
            out.append(Probe(spec.path, full, "order", o, value, "flag-order-ignored"))
    return out


def _outcome(run: Run, baseline: Run | None, help_text: str) -> str:
    if run.launch_error:
        return "error"
    if classify.crash_kind(run.out, run.code):
        return "crash"
    if run.timed_out:
        return "accepted" if baseline is not None and baseline.timed_out else "hang"
    if run.code == 0:
        return "help" if classify.looks_like_help(run.out, help_text) else "accepted"
    if (
        baseline is not None
        and baseline.code not in (None, 0, *_USAGE_EXITS)
        and run.code == baseline.code
        and not classify.looks_like_failure(baseline.out)
        and classify.similar(run.out, baseline.out, 0.9)
    ):
        # Gate-style CLIs exit non-zero as a normal verdict (lint found issues, budget
        # unknown). Same code and same answer as the plain command = the value was ignored.
        return "accepted"
    return "rejected"


def _discover(runner: Runner, target: tuple[str, ...], settings: Settings) -> tuple[list[CommandResult], str | None]:
    """Breadth-first walk of the command tree using --help. Returns results and a launch error."""
    results: list[CommandResult] = []
    root_help: str | None = None
    queue: list[tuple[tuple[str, ...], int]]
    queue = [(p, settings.depth) for p in settings.only] if settings.only else [((), settings.depth)]
    seen: set[tuple[str, ...]] = set()
    while queue and len(results) < settings.max_commands:
        path, depth_left = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        run = runner.run(target + path + ("--help",))
        if run.launch_error:
            if not path:
                return results, run.launch_error
            continue
        text = run.out
        spec = parse_help(text, path)
        if not spec.options and not spec.subcommands:
            alt = runner.run(target + path + ("-h",))
            if alt.out.strip() and not alt.launch_error:
                alt_spec = parse_help(alt.out, path)
                if alt_spec.options or alt_spec.subcommands:
                    run, spec = alt, alt_spec
        spec.help_exit = run.code
        if not path and run.code != 0 and not spec.options and not spec.subcommands:
            line = classify.first_line(run.out) or "no output"
            return results, f"`{' '.join(target)} --help` exited {run.code} with nothing argprobe can read ({line})"
        if path and root_help is not None and classify.similar(text, root_help) and not settings.only:
            continue  # the "subcommand" just printed the root help: not a real command
        if not path:
            root_help = text
        result = CommandResult(spec)
        kind = classify.crash_kind(run.out, run.code)
        if kind:
            result.skipped = f"--help crashed: {classify.crash_summary(run.out, kind)}"
        elif any(path[: len(s)] == s for s in settings.skip):
            result.skipped = "skipped by --skip"
        elif (
            path
            and not spec.subcommands
            and path[-1].lower() in RISKY
            and not settings.include_risky
            and path not in settings.only
        ):
            result.skipped = f"'{path[-1]}' may change state; probe it with --only '{' '.join(path)}' or --include-risky"
        results.append(result)
        if depth_left > 0 and not result.skipped:
            for sub in spec.subcommands:
                queue.append((path + (sub,), depth_left - 1))
    return results, None


def probe_cli(target: tuple[str, ...], runner: Runner, settings: Settings) -> Report:
    started = time.monotonic()
    commands, launch_error = _discover(runner, target, settings)
    if launch_error:
        return Report(target, [], [], 0, runner.count, time.monotonic() - started, launch_error=launch_error)
    planned: list[Probe] = []
    per_cmd: dict[tuple[str, ...], list[Probe]] = {}
    truncated = False
    by_path = {c.spec.path: c.spec for c in commands}
    for c in commands:
        if c.skipped:
            continue
        ps = plan_command(
            c.spec, target, settings.fill.get(c.spec.path, ()), settings.typos_per_command, by_path, settings.side_effects
        )
        if len(planned) + len(ps) > settings.max_probes:
            truncated = True
            c.skipped = "probe budget reached (raise --max-probes)"
            continue
        per_cmd[c.spec.path] = ps
        planned.extend(ps)
    if settings.plan_only:
        return Report(target, commands, [], len(planned), runner.count, time.monotonic() - started, planned, truncated)

    findings: list[Finding] = []
    with ThreadPoolExecutor(max_workers=max(1, settings.jobs)) as pool:
        for c in commands:
            todo = per_cmd.get(c.spec.path)
            if not todo:
                continue
            findings.extend(_judge_command(c, todo, runner, pool, settings))
    findings.sort(key=lambda f: (("error", "warn", "info").index(f.severity), f.command, f.rule, f.option or ""))
    total = sum(c.probes for c in commands)
    return Report(target, commands, findings, total, runner.count, time.monotonic() - started, [], truncated)


def _judge_command(c: CommandResult, ps: list[Probe], runner: Runner, pool: ThreadPoolExecutor, settings: Settings) -> list[Finding]:
    spec = c.spec
    first = list(pool.map(lambda p: runner.run(p.argv), ps[:2]))
    base_run, unknown_run = first
    help_text = spec.help_text
    c.baseline = _outcome(base_run, None, help_text)
    if (
        c.baseline == "rejected"
        and base_run.code not in _USAGE_EXITS
        and not classify.looks_like_failure(base_run.out)
    ):
        c.baseline = "verdict"  # a normal non-zero answer, not an argument error
    c.baseline_code = base_run.code
    findings: list[Finding] = []
    fill = settings.fill.get(spec.path, ())

    crash_by_key: dict[str, Finding] = {}
    crash_values: dict[str, list[str]] = {}

    def crash(probe: Probe, run: Run) -> None:
        kind = classify.crash_kind(run.out, run.code) or "crash"
        summary = classify.crash_summary(run.out, kind)
        # One finding per option (or per summary for option-less probes); later values
        # that crash the same option are listed on it instead of repeated.
        key = f"opt:{probe.option.name}" if probe.option and probe.kind == "value" else f"sum:{summary}"
        if key in crash_by_key:
            if probe.value:
                crash_values[key].append(probe.value)
            return
        what = "the plain command" if probe.kind == "baseline" else (
            f"{probe.option.name} {probe.value}" if probe.option else f"{probe.value}"
        )
        crash_by_key[key] = _finding("crash", False, probe, run, f"{what} -> {summary}")
        crash_values[key] = []

    if c.baseline == "crash":
        crash(ps[0], base_run)
    required = [o for o in spec.options if o.required and not (set(o.flags) & set(fill))]
    if required and c.baseline in ("accepted", "verdict"):
        names = ", ".join(o.name for o in required)
        findings.append(_finding("required-not-enforced", False, ps[0], base_run, f"exit {base_run.code} without {names}", option=required[0].name))

    unknown_state = _outcome(unknown_run, base_run, help_text)
    if unknown_state == "accepted":
        weaker = unknown_run.code not in (0, None)
        how = "kept running like the plain command" if unknown_run.timed_out else f"exit {unknown_run.code}: {classify.first_line(unknown_run.out)!r}"
        findings.append(_finding("unknown-flag-accepted", weaker, ps[1], unknown_run, how))
    elif unknown_state == "help":
        findings.append(_finding("unknown-flag-accepted", True, ps[1], unknown_run, "printed help and exited 0"))
    elif unknown_state == "crash":
        crash(ps[1], unknown_run)
    elif unknown_state == "hang":
        findings.append(_finding("hang", False, ps[1], unknown_run, f"still running after {unknown_run.seconds:.0f}s"))
    elif (
        unknown_state == "rejected"
        and c.baseline in ("accepted", "verdict", "help")
        and not classify.names_token(unknown_run.out, UNKNOWN_FLAG)
    ):
        # Only when the plain command succeeds: otherwise the error may rightly be about
        # the other problem (a missing subcommand or positional), not our flag.
        findings.append(_finding("unknown-flag-unnamed", False, ps[1], unknown_run, f"error text: {classify.first_line(unknown_run.out)!r}"))

    rest = [p for p in ps[2:] if p.kind != "effect"]
    effect_ps = [p for p in ps[2:] if p.kind == "effect"]
    if unknown_state in ("accepted", "help"):
        rest = [p for p in rest if p.kind != "typo"]  # same defect, already reported once
    runs = list(pool.map(lambda p: runner.run(p.argv), rest))
    c.probes = 2 + len(rest) + len(effect_ps)
    hung_options: set[str] = set()
    after_state: dict[tuple[str, str | None], str] = {}
    for probe, run in zip(rest, runs):
        if probe.kind == "value" and probe.option:
            after_state[(probe.option.name, probe.value)] = _outcome(run, base_run, help_text)
    ordered = sorted(zip(rest, runs), key=lambda pr: pr[0].kind == "order")  # pairs first
    for probe, run in ordered:
        state = _outcome(run, base_run, help_text)
        opt = probe.option
        if probe.kind == "order":
            paired = after_state.get((opt.name, probe.value)) if opt else None
            if opt and state == "accepted" and paired == "rejected" and c.baseline != "rejected":
                detail = (
                    f"{opt.name} {probe.value} is rejected after the subcommand but accepted before it "
                    f"(exit {run.code}): the subcommand's default overwrote it"
                )
                findings.append(_finding("flag-order-ignored", opt.inferred, probe, run, detail))
            elif state == "crash":
                crash(probe, run)
            continue
        inferred = bool(opt and opt.inferred)
        if state == "crash":
            crash(probe, run)
        elif state == "hang":
            key = opt.name if opt else ""
            if key not in hung_options:
                hung_options.add(key)
                findings.append(_finding("hang", False, probe, run, f"{key} {probe.value}: still running after {run.seconds:.0f}s"))
        elif state == "accepted" and probe.rule:
            via_verdict = run.code not in (0, None)
            detail = "kept running like the plain command" if run.timed_out else f"exit {run.code}: {classify.first_line(run.out)!r}"
            if probe.kind == "typo":
                detail = f"{probe.value} (typo of {opt.name if opt else '?'}) {detail}"
            if via_verdict:
                detail += " (same non-zero answer as the plain command)"
            weaker = (inferred and probe.kind == "value") or via_verdict
            findings.append(_finding(probe.rule, weaker, probe, run, detail))
        elif state == "rejected" and c.baseline == "rejected":
            c.masked += 1
    traced = list(pool.map(lambda p: runner.run_traced(p.argv), effect_ps))
    named: dict[str, dict[str, tuple[Probe, Run, list[Change]]]] = {}
    for probe, (run, changes) in zip(effect_ps, traced):
        if run.launch_error:
            continue
        if _outcome(run, base_run, help_text) == "crash":
            crash(probe, run)
        if probe.rule == "dry-run-wrote":
            real = meaningful(changes)
            if real:
                only_dirs = all(ch.is_dir for ch in real)
                findings.append(_finding("dry-run-wrote", only_dirs, probe, run, _dry_detail(run, real)))
        elif probe.option and probe.rule:
            named.setdefault(probe.option.name, {})[probe.rule] = (probe, run, changes)
    for group in named.values():
        found = _escape_finding(group)
        if found:
            findings.append(found)
    for key, f in crash_by_key.items():
        more = crash_values[key]
        if more:
            f = replace(f, detail=f"{f.detail} (also crashes on: {', '.join(more)})")
        findings.append(f)
    return findings


def _written(changes: list[Change], marker: str) -> list[Change]:
    return [
        ch for ch in meaningful(changes)
        if not ch.is_dir and ch.how in ("created", "modified") and marker in ch.path.rsplit("/", 1)[-1]
    ]


def _dry_detail(run: Run, changes: list[Change]) -> str:
    shown = ", ".join(f"{ch.path} ({ch.how})" for ch in changes[:3])
    more = f" and {len(changes) - 3} more" if len(changes) > 3 else ""
    flag = "" if run.code == 0 else f" (exit {run.code})"
    return f"the dry run changed the scratch tree{flag}: {shown}{more}"


def _escape_finding(group: dict[str, tuple[Probe, Run, list[Change]]]) -> Finding | None:
    """Compare where an ordinary name lands with where a ../ name lands. Without a file for
    the ordinary name the command did not write (or needs --fill): no verdict."""
    if "name-benign" not in group or "name-escapes" not in group:
        return None
    ok_dirs = {parent(ch.path) for ch in _written(group["name-benign"][2], NAME_OK)}
    if not ok_dirs:
        return None
    probe, run, changes = group["name-escapes"]
    outside = [ch for ch in _written(changes, "argprobe-escape") if parent(ch.path) not in ok_dirs]
    if not outside or probe.option is None:
        return None
    where = sorted(ok_dirs)[0]
    detail = (
        f"{probe.option.name} {NAME_ESCAPE} wrote {outside[0].path}, outside {where}/ "
        f"where {probe.option.name} {NAME_OK} writes"
    )
    return _finding("name-escapes", False, probe, run, detail)


def _finding(rule: str, downgrade: bool, probe: Probe, run: Run, detail: str, option: str | None = None) -> Finding:
    opt = option or (probe.option.name if probe.option else None)
    value = probe.value if probe.kind in ("value", "unknown", "typo", "order", "effect") else None
    return Finding(
        rule=rule,
        severity=severity_for(rule, downgrade),
        command=probe.path,
        argv=probe.argv,
        option=opt,
        value=value,
        detail=detail,
        exit_code=run.code,
    )
