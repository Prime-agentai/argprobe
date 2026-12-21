"""Read a CLI's ``--help`` text into a :class:`CommandSpec`.

No knowledge of the program's language is needed. The parser understands the layouts that
argparse, optparse, click/typer, clap, cobra and commander print, which covers most CLIs an
agent will meet. Anything it cannot read is simply not probed; it never guesses an option
into existence.
"""

from __future__ import annotations

import re

from .model import CommandSpec, Option

_BOX = re.compile(r"[│┃|]\s?")
_OPTION_LINE = re.compile(r"^(?P<indent>[ \t]{1,14})(?P<spec>-{1,2}[A-Za-z0-9?].*)$")
_FLAG = re.compile(r"^(-{1,2}[A-Za-z0-9?][A-Za-z0-9_.?\-]*)(\[?=.*)?$")
_SPLIT_HELP = re.compile(r"\s{2,}|\t")

_INT_META = {
    "int", "integer", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32",
    "uint64", "n", "num", "count", "port", "integer range", "jobs", "lines", "depth", "limit",
    "<n>", "<num>", "<int>", "<count>", "<port>",
}
_FLOAT_META = {
    "float", "float32", "float64", "number", "seconds", "secs", "sec", "ratio", "fraction",
    "float range", "decimal", "ms", "millis", "milliseconds", "<seconds>", "<number>", "percent",
    "pct", "percentage", "usd", "dollars", "amount", "<percent>",
}
_PATH_META = {
    "file", "path", "dir", "directory", "filename", "filepath", "folder", "file_or_dir",
    "files", "paths", "dirs", "<file>", "<path>", "<dir>",
}
# Generic metavars that say nothing about the type; for these the option *name* decides.
_GENERIC_META = {"string", "str", "text", "value", "val", "arg", "args", "strings", "x"}

_INT_NAME = re.compile(
    r"(?:^|[-_])(limit|count|max|min|jobs|workers|threads|retries|retry|depth|top|size|port|"
    r"num|number|page|per[-_]page|width|height|lines|tail|head|days|hours|batch|concurrency|"
    r"parallel|parallelism|attempts|retention|keep|capacity|backlog|n)(?:$|[-_])",
    re.I,
)
_FLOAT_NAME = re.compile(
    r"(?:^|[-_])(timeout|interval|delay|ttl|threshold|budget|rate|seconds|secs|wait|"
    r"temperature|ratio|backoff|every|period|frequency|freq|ms|sec|secs|minutes|mins)(?:$|[-_])",
    re.I,
)
_PATH_NAME = re.compile(r"(?:^|[-_])(file|path|dir|directory|config|manifest|input|root)(?:$|[-_])", re.I)

_CHOICES_PATTERNS = [
    re.compile(r"\[possible values: ([^\]]+)\]"),  # clap
    re.compile(r"\(choices: ([^)]+)\)"),  # commander
    re.compile(r"\{([\w.+/\-]+(?:\|[\w.+/\-]+)+)\}"),  # gh/cobra prose: {open|closed|all}
    re.compile(r"\[choices: ([^\]]+)\]"),  # yargs
]
_CHOICE_ITEM = re.compile(r"^[\w.+/\-:]+$")
_REQUIRED_HINT = re.compile(r"\[required\]|\(required\)", re.I)

_SECTION = re.compile(
    r"^\s{0,2}(?P<name>[A-Za-z][A-Za-z /-]*?)?\s*(?P<kind>sub-?commands|commands)\s*:?\s*$", re.I
)
_ENTRY = re.compile(r"^\s{2,}(?P<name>[a-z0-9][\w.\-]*)(?::|,|\s{2,}|\s+[\[<]|\s*$)")
_SKIP_SUBCOMMANDS = {"help", "completion", "completions", "__complete", "__completenodesc"}
_SUBPARSERS = re.compile(r"\{([\w.\-]+(?:,[\w.\-]+)+)\}\s*\.\.\.")


def detect_style(text: str) -> str:
    low = text.lower()
    if "available commands:" in low or ("inherited flags" in low) or re.search(r"^flags:?\s*$", text, re.M | re.I):
        return "cobra"
    if "[possible values:" in text or re.search(r"-h, --help\s+Print help", text):
        return "clap"
    if "show this message and exit" in low:
        return "click"
    if "display help for command" in low:
        return "commander"
    if text.lstrip().startswith("usage:") or "show this help message and exit" in low:
        return "argparse"
    if re.search(r"^Usage:", text, re.M) and re.search(r"^\S.* Options:\s*$", text, re.M):
        return "optparse"
    return "unknown"


def _norm_meta(meta: str) -> str:
    m = meta.strip().strip(".").strip()
    if m.startswith("[") and m.endswith("]"):
        m = m[1:-1]
    m = m.strip("=").strip()
    return m.lower()


def _split_choices(raw: str, sep: str) -> tuple[str, ...]:
    items = [i.strip().strip("'\"`") for i in raw.split(sep)]
    items = [i for i in items if i]
    if len(items) >= 2 and all(_CHOICE_ITEM.match(i) for i in items):
        return tuple(items)
    return ()


def _choices_from_meta(meta: str) -> tuple[str, ...]:
    m = meta.strip()
    for open_, close, seps in (("{", "}", ",|"), ("[", "]", "|"), ("<", ">", "|")):
        if m.startswith(open_) and m.endswith(close):
            inner = m[1:-1]
            for sep in seps:
                if sep in inner:
                    got = _split_choices(inner, sep)
                    if got:
                        return got
    return ()


def _choices_from_help(help_text: str) -> tuple[str, ...]:
    for pat in _CHOICES_PATTERNS:
        m = pat.search(help_text)
        if m:
            raw = m.group(1)
            sep = "|" if "|" in raw else ","
            got = _split_choices(raw, sep)
            if got:
                return got
    return ()


def _classify(flags: tuple[str, ...], meta: str, help_text: str) -> tuple[str, tuple[str, ...], bool]:
    """Return (kind, choices, inferred)."""
    choices = _choices_from_meta(meta) or _choices_from_help(help_text)
    if not meta:
        # Typer/rich puts the type in the next column: ``--count  INTEGER  help``.
        first = help_text.split(" ", 1)[0] if help_text else ""
        if first in ("INTEGER", "FLOAT", "PATH", "FILE", "TEXT") and first.isupper():
            meta = first
        else:
            return "flag", (), False
    if choices:
        return "choice", choices, False
    m = _norm_meta(meta)
    bare = m.strip("<>")
    if m in _INT_META or bare in _INT_META or "integer" in m:
        return "int", (), False
    if m in _FLOAT_META or bare in _FLOAT_META:
        return "float", (), False
    if bare == "duration":
        return "duration", (), False
    if m in _PATH_META or bare in _PATH_META or re.search(r"(^|_|-)(file|path|dir)$", bare):
        return "path", (), False
    names = [f.lstrip("-") for f in flags if f.startswith("--")] or [f.lstrip("-") for f in flags]
    generic = bare in _GENERIC_META or any(bare.replace("-", "_") == n.replace("-", "_").lower() for n in names)
    if generic:
        for n in names:
            if _FLOAT_NAME.search(n):
                return "float", (), True
            if _INT_NAME.search(n):
                return "int", (), True
            if _PATH_NAME.search(n):
                return "path", (), True
    return "string", (), False


def _parse_spec(spec: str) -> tuple[tuple[str, ...], str, bool] | None:
    """Split ``-L, --limit int`` into flags and a metavar. None if it is not an option."""
    tokens = [t.rstrip(",") if t.startswith("-") else t for t in re.split(r",\s+|\s+", spec.strip()) if t]
    flags: list[str] = []
    meta_parts: list[str] = []
    equals = False
    for tok in tokens:
        m = _FLAG.match(tok)
        if m and not tok[1:].isdigit():
            flag = m.group(1).rstrip(".")
            if flag in ("-", "--"):
                return None
            flags.append(flag)
            if m.group(2):
                equals = True
                attached = m.group(2).lstrip("[").lstrip("=").rstrip("]")
                if attached and attached not in meta_parts:
                    meta_parts.append(attached)
        elif flags and tok not in meta_parts:
            meta_parts.append(tok)
    if not flags:
        return None
    meta = " ".join(meta_parts)
    if meta.endswith("..."):
        meta = meta[:-3].strip()
    # argparse ``--foo FOO [FOO ...]``: keep the first metavar only.
    if " [" in meta and not meta.startswith("["):
        meta = meta.split(" [", 1)[0]
    return tuple(flags), meta, equals


def parse_options(text: str) -> list[Option]:
    lines = [_BOX.sub("  ", ln, count=1) if ln.lstrip().startswith(("│", "┃")) else ln for ln in text.splitlines()]
    opts: list[Option] = []
    seen: set[str] = set()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        m = _OPTION_LINE.match(line)
        if not m:
            i += 1
            continue
        indent = len(m.group("indent").expandtabs())
        body = m.group("spec")
        parts = _SPLIT_HELP.split(body, maxsplit=1)
        parsed = _parse_spec(parts[0])
        if parsed is None:
            i += 1
            continue
        flags, meta, equals = parsed
        help_parts = [parts[1].strip()] if len(parts) > 1 else []
        j = i + 1
        while j < len(lines):
            nxt = lines[j].rstrip()
            if not nxt.strip():
                break
            nind = len(nxt) - len(nxt.lstrip())
            if nind <= indent or _OPTION_LINE.match(nxt) and nind <= indent + 4:
                break
            help_parts.append(nxt.strip())
            j += 1
        help_text = " ".join(help_parts)
        i = j
        if any(f in seen for f in flags) or any(f in ("--help", "-h", "--version", "-V") for f in flags):
            continue
        kind, choices, inferred = _classify(flags, meta, help_text)
        required = bool(_REQUIRED_HINT.search(help_text))
        opts.append(Option(flags, meta, kind, choices, required, help_text, inferred, equals))
        seen.update(flags)
    return opts


def _usage_block(text: str) -> str:
    lines = text.splitlines()
    for idx, ln in enumerate(lines):
        if re.match(r"^\s*usage:", ln, re.I):
            block = [re.sub(r"^\s*usage:\s*", "", ln, flags=re.I)]
            for nxt in lines[idx + 1 :]:
                if not nxt.strip():
                    if block == [""]:
                        continue
                    break
                if re.match(r"^\S", nxt) and block != [""]:
                    break
                block.append(nxt.strip())
            return " ".join(b for b in block if b)
    return ""


def required_from_usage(text: str) -> set[str]:
    """Options the usage line shows outside any ``[...]`` or ``(...)`` group."""
    usage = _usage_block(text)
    out: set[str] = set()
    depth = 0
    token = ""
    token_depth = 0
    for ch in usage + " ":
        if ch.isspace() or ch in "[]()|":
            if token.startswith("--") and token_depth == 0:
                out.add(token.split("=", 1)[0])
            token = ""
            if ch in "[(":
                depth += 1
            elif ch in "])":
                depth = max(0, depth - 1)
            continue
        if not token:
            token_depth = depth
        token += ch
    return {t for t in out if re.match(r"^--[A-Za-z0-9][\w\-]*$", t)}


def parse_subcommands(text: str) -> list[str]:
    found: list[str] = []
    usage = _usage_block(text)
    m = _SUBPARSERS.search(usage) or _SUBPARSERS.search(text)
    if m:
        found.extend(m.group(1).split(","))
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        sm = _SECTION.match(lines[i])
        name = (sm.group("name") or "").lower() if sm else ""
        if not sm or "alias" in name:
            i += 1
            continue
        i += 1
        while i < len(lines) and lines[i].strip():
            em = _ENTRY.match(lines[i])
            if em:
                found.append(em.group("name").rstrip(":,"))
            elif not lines[i].startswith((" ", "\t")):
                break
            i += 1
    out: list[str] = []
    for f in found:
        if f not in out and f not in _SKIP_SUBCOMMANDS and not f.startswith("-"):
            out.append(f)
    return out


def parse_help(text: str, path: tuple[str, ...] = ()) -> CommandSpec:
    options = parse_options(text)
    req = required_from_usage(text)
    if req:
        options = [
            Option(o.flags, o.metavar, o.kind, o.choices, True, o.help, o.inferred, o.equals)
            if (o.long in req and not o.required)
            else o
            for o in options
        ]
    return CommandSpec(
        path=path,
        options=options,
        subcommands=parse_subcommands(text),
        style=detect_style(text),
        help_text=text,
    )
