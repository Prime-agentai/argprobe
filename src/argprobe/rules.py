"""The rules argprobe checks, with why each matters to an agent and how to fix it."""

from __future__ import annotations

from dataclasses import dataclass

SEVERITIES = ("error", "warn", "info")
_DOWN = {"error": "warn", "warn": "info", "info": "info"}


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    title: str
    why: str
    fix: dict[str, str]


def _r(id: str, severity: str, title: str, why: str, **fix: str) -> Rule:
    return Rule(id, severity, title, why, fix)


RULES: dict[str, Rule] = {
    r.id: r
    for r in [
        _r(
            "unknown-flag-accepted", "error",
            "An unknown flag exits 0: the flag is dropped and the command runs anyway.",
            "An agent that guesses a flag name gets a success exit code for work it did not "
            "ask for (AXI principle 6: unknown flags fail loud).",
            argparse="use parse_args(), not parse_known_args(), and do not catch SystemExit",
            click="do not set ignore_unknown_options / allow_extra_args on the command",
            clap="remove allow_external_subcommands / trailing_var_arg catch-alls on this command",
            cobra="do not set FParseErrWhitelist.UnknownFlags or DisableFlagParsing",
            commander="remove .allowUnknownOption() and .allowExcessArguments()",
            generic="reject any argv token that starts with '-' and is not a declared flag",
        ),
        _r(
            "typo-flag-accepted", "error",
            "A one-letter typo of a real flag exits 0.",
            "`--querry x` running an unfiltered query is the AXI #229 failure: the agent reads "
            "the result as filtered.",
            argparse="same fix as unknown-flag-accepted; also consider allow_abbrev=False",
            generic="match flags exactly; never by substring or prefix",
        ),
        _r(
            "invalid-choice-accepted", "error",
            "A value outside the option's listed choices exits 0.",
            "`--transparency transparnt` reporting success and changing nothing is how agents "
            "silently lose writes.",
            argparse="add choices=[...] to add_argument",
            click="use type=click.Choice([...])",
            clap="use value_parser([...]) or a ValueEnum",
            cobra="validate in PreRunE and return an error naming the allowed values",
            commander="use new Option(...).choices([...])",
            generic="validate against the allowed set and exit non-zero naming the choices",
        ),
        _r(
            "non-number-accepted", "error",
            "A non-number (`abc`) for a numeric option exits 0.",
            "The value was ignored or defaulted; the agent's limit/timeout never applied.",
            argparse="add type=int (or a validator function) to add_argument",
            click="use type=int or click.IntRange(...)",
            clap="use value_parser!(u32) or a typed field",
            cobra="declare the flag with IntVar/DurationVar instead of StringVar",
            commander="add an argParser that throws InvalidArgumentError",
            generic="parse the number up front and exit 2 with a message on failure",
        ),
        _r(
            "non-finite-accepted", "warn",
            "`nan`, `inf` or `1e999` for a numeric option exits 0.",
            "Python's float() accepts these; a timeout of nan never fires and a budget of inf "
            "never stops.",
            argparse="type=finite_float where finite_float rejects math.isfinite(x) == False",
            click="use click.FloatRange(min, max) (it rejects nan)",
            generic="check math.isfinite / Number.isFinite after parsing",
        ),
        _r(
            "negative-accepted", "info",
            "`-1` for a count/limit/timeout-style option exits 0.",
            "Sometimes -1 means 'unlimited' on purpose; often it is a slice like items[:-1] "
            "that silently drops the last item. Informational.",
            argparse="type=positive_int / non_negative_int validators",
            click="click.IntRange(min=0)",
            generic="validate the range and document any sentinel value",
        ),
        _r(
            "missing-file-accepted", "warn",
            "An input path that does not exist exits 0.",
            "A typo'd path read as an empty input reports a clean, empty result: the agent "
            "concludes there is nothing there.",
            argparse="check Path(x).exists() in a type= validator, or open with argparse.FileType",
            click="use click.Path(exists=True)",
            generic="fail with 'no such file: <path>' before doing any work",
        ),
        _r(
            "bad-date-accepted", "warn",
            "A value that is not a date or duration (`argprobe-not-a-date`) for a --since/--before-style option exits 0.",
            "The filter was dropped or defaulted, so a report for 'the last week' silently covers "
            "everything: the agent reads an unfiltered answer as a filtered one.",
            argparse="type=parse_when, a function that raises ArgumentTypeError on anything it cannot parse",
            click="use a click.ParamType that calls self.fail(...) or click.DateTime(formats=[...])",
            generic="parse the value up front, exit 2 naming the accepted forms (e.g. 7d, 2024-01-31)",
        ),
        _r(
            "flag-order-ignored", "error",
            "An option given before the subcommand is accepted although the same value is rejected after it.",
            "The subcommand's own default silently overwrote the global value (argparse sub-parsers do this "
            "to a shared dest), so `tool --root X status` reads the default root: the agent's flag had no effect.",
            argparse="give the subparser's option default=argparse.SUPPRESS, or declare it on the parent only",
            click="use a group-level option and read it through ctx.obj / ctx.parent",
            generic="declare each option once; a value set before the subcommand must survive it",
        ),
        _r(
            "dry-run-wrote", "error",
            "A command run with its --dry-run flag created, changed or deleted files.",
            "Agents are told to preview first and trust the answer. A preview that writes is "
            "worse than none: the agent believes nothing happened (obra/personal-agent-tooling#2: "
            "`config set ... --dry-run` returned ok and wrote config.json).",
            argparse="return before the first write when args.dry_run; test it with a before/after tree diff",
            click="check ctx.params['dry_run'] in the one function that writes, not at each call site",
            generic="route every write through one helper that is a no-op under --dry-run",
        ),
        _r(
            "name-escapes", "warn",
            "A name option given `../argprobe-escape` wrote its file outside the directory where an "
            "ordinary name lands.",
            "A name chosen by an agent (or by text an agent read) should never pick the directory "
            "(simonw/llm#2084: `--save ../escape` wrote one level above the templates folder).",
            argparse="type=safe_name, a function that rejects '/', a backslash and '..' with ArgumentTypeError",
            click="use a click.ParamType that rejects path separators and '..'",
            generic="allow only [A-Za-z0-9._-] in names, or resolve the final path and check it is inside the directory",
        ),
        _r(
            "required-not-enforced", "error",
            "Help marks an option required, but the command exits 0 without it.",
            "The command ran with a missing input instead of saying what it needs.",
            argparse="add required=True to add_argument",
            click="add required=True to the option",
            generic="check required inputs before doing any work",
        ),
        _r(
            "crash", "error",
            "A probe made the CLI crash (traceback, panic, fatal signal) instead of printing "
            "a usage error.",
            "A stack trace costs an agent hundreds of tokens and still does not say which "
            "argument was wrong.",
            generic="validate the argument at parse time and exit 2 with a one-line message",
        ),
        _r(
            "hang", "error",
            "A probe kept the CLI running past the timeout with stdin closed, while the plain "
            "command returns.",
            "An agent's tool call blocks until its own timeout; usually a prompt or a retry "
            "loop on a bad value (AXI: no interactive prompts).",
            generic="never prompt when stdin is not a TTY; bound every retry loop",
        ),
        _r(
            "unknown-flag-unnamed", "warn",
            "The error for an unknown flag does not name the flag.",
            "The agent cannot tell which of its arguments to fix.",
            generic="print `unknown flag: --x` (and the closest real flag, if any)",
        ),
    ]
}


def severity_for(rule: str, inferred: bool) -> str:
    sev = RULES[rule].severity
    return _DOWN[sev] if inferred else sev


def fix_hint(rule: str, style: str) -> str:
    fixes = RULES[rule].fix
    return fixes.get(style) or fixes.get("generic", "")


def at_least(severity: str, threshold: str) -> bool:
    if threshold == "never":
        return False
    return SEVERITIES.index(severity) <= SEVERITIES.index(threshold)
