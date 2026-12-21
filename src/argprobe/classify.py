"""Decide what a probe's output means: a crash, a help screen, or a normal answer."""

from __future__ import annotations

import difflib
import re

_CRASH = [
    ("python", re.compile(r"^Traceback \(most recent call last\):", re.M)),
    ("rust", re.compile(r"^thread '[^']*' panicked at", re.M)),
    ("go", re.compile(r"^panic: .*\n(?:.*\n)*?goroutine \d+ \[", re.M)),
    ("java", re.compile(r"^Exception in thread \"[^\"]+\" [\w.$]+", re.M)),
    ("node", re.compile(r"^\w*(?:Error|Exception)\b.*\n(?:\s+at .+\n?){2,}", re.M)),
    ("ruby", re.compile(r"^\S+\.rb:\d+:in [`'].+\(\w+(?:::\w+)*\)$", re.M)),
]
_SIGNALS = {-11: "SIGSEGV", -6: "SIGABRT", -7: "SIGBUS", -8: "SIGFPE", -4: "SIGILL", 139: "SIGSEGV", 134: "SIGABRT"}


def crash_kind(out: str, code: int | None) -> str | None:
    for name, pat in _CRASH:
        if pat.search(out):
            return name
    if code is not None and code in _SIGNALS:
        return _SIGNALS[code]
    return None


def crash_summary(out: str, kind: str) -> str:
    """One line that names the failure: the exception line, the panic message, ..."""
    lines = [ln.rstrip() for ln in out.splitlines() if ln.strip()]
    if kind == "python":
        for ln in reversed(lines):
            if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Interrupt|Exit)\b", ln) or re.match(r"^[A-Z]\w+: ", ln):
                return ln[:160]
    if kind == "rust":
        for i, ln in enumerate(lines):
            if "panicked at" in ln:
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                return (ln + (" " + nxt if nxt and not nxt.startswith("note:") else ""))[:160]
    if kind == "go":
        for ln in lines:
            if ln.startswith("panic: "):
                return ln[:160]
    if kind in ("node", "java"):
        for ln in lines:
            if re.match(r"^(Exception in thread|\w*(Error|Exception)\b)", ln):
                return ln[:160]
    if kind.startswith("SIG"):
        return f"killed by {kind}"
    return (lines[-1] if lines else kind)[:160]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:2000]


def similar(a: str, b: str, threshold: float = 0.85) -> bool:
    x, y = _norm(a), _norm(b)
    if not x or not y:
        return False
    if x == y:
        return True
    matcher = difflib.SequenceMatcher(None, x, y, autojunk=False)
    return matcher.quick_ratio() >= threshold and matcher.ratio() >= threshold


def looks_like_help(out: str, help_text: str) -> bool:
    """True when the output is the command's help/usage screen rather than real work."""
    o = _norm(out)
    if not o:
        return False
    if re.match(r"^usage:", o, re.I):
        return True
    return similar(out, help_text)


_USAGE_ERROR = re.compile(
    r"^\s*usage:|\b(unrecognized|unknown (option|flag|argument|command|subcommand)|"
    r"invalid (value|choice|option|argument|int|float)|required|missing (argument|option|value)|"
    r"no such (option|file|command)|expected (one )?argument|not a valid|cannot be parsed)",
    re.I | re.M,
)


def looks_like_usage_error(out: str) -> bool:
    return bool(_USAGE_ERROR.search(out))


_FAILURE = re.compile(
    r"fatal:|\berror\b|not a git repository|auth login|please (run|provide|specify|set)|"
    r"permission denied|not logged in|log in|could not|cannot|can't|unable to|\bfailed\b|"
    r"no such|not found|does not exist|traceback|exception|missing|required|invalid|"
    r"authenticat|unauthori[sz]ed|forbidden|credential|\btoken\b|_TOKEN\b|sign in|to get started|"
    r"environment variable|not configured|connection refused|network is unreachable|denied",
    re.I,
)


def looks_like_failure(out: str) -> bool:
    """Error-ish output: the command could not do its work (auth, wrong dir, bad input)."""
    return bool(_FAILURE.search(out)) or looks_like_usage_error(out)


def names_token(out: str, token: str) -> bool:
    """True when an error message names the offending flag (with or without dashes)."""
    if token in out:
        return True
    bare = token.lstrip("-")
    return len(bare) > 3 and bare in out


def first_line(out: str) -> str:
    for ln in out.splitlines():
        if ln.strip():
            return ln.strip()[:120]
    return ""
