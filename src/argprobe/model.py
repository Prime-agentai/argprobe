"""Plain data types shared by the parser, the prober and the reports."""

from __future__ import annotations

from dataclasses import dataclass, field

# What an option's value is, as far as its --help text tells us.
#   flag      takes no value
#   int       whole number (metavar int/INTEGER/N/COUNT/PORT ..., or a numeric-sounding name)
#   float     real number (float/FLOAT/SECONDS ...)
#   duration  Go-style duration (cobra's `duration` type)
#   choice    one of a listed set ({a,b}, [a|b], [possible values: a, b], (choices: ...))
#   path      a file or directory
#   string    anything else that takes a value
KINDS = ("flag", "int", "float", "duration", "choice", "path", "string")


@dataclass(frozen=True)
class Option:
    flags: tuple[str, ...]
    metavar: str = ""
    kind: str = "flag"
    choices: tuple[str, ...] = ()
    required: bool = False
    help: str = ""
    # True when the kind came from the option's name (``--limit LIMIT``) rather than a
    # declared type (``--limit int``). Findings that depend on an inferred kind are
    # reported one severity lower, because the guess can be wrong.
    inferred: bool = False
    # True when --help showed the value attached with ``=`` (``--color[=WHEN]``).
    equals: bool = False

    @property
    def long(self) -> str | None:
        for f in self.flags:
            if f.startswith("--"):
                return f
        return None

    @property
    def name(self) -> str:
        return self.long or self.flags[0]

    @property
    def takes_value(self) -> bool:
        return self.kind != "flag"


@dataclass
class CommandSpec:
    path: tuple[str, ...]
    options: list[Option] = field(default_factory=list)
    subcommands: list[str] = field(default_factory=list)
    style: str = "unknown"
    help_text: str = ""
    help_exit: int | None = None

    @property
    def label(self) -> str:
        return " ".join(self.path) if self.path else "(root)"

    def option_names(self) -> set[str]:
        return {f for o in self.options for f in o.flags}


@dataclass(frozen=True)
class Run:
    argv: tuple[str, ...]
    code: int | None
    out: str
    seconds: float
    timed_out: bool = False
    launch_error: str | None = None

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out


@dataclass(frozen=True)
class Change:
    """One difference in the scratch tree between before and after a run."""

    path: str  # relative to the traced root, '/' separated: cwd/x.json, home/.config/t/a.yaml
    how: str  # created | modified | deleted
    is_dir: bool = False


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    command: tuple[str, ...]
    argv: tuple[str, ...]
    option: str | None
    value: str | None
    detail: str
    exit_code: int | None

    @property
    def fingerprint(self) -> str:
        """Stable id for baselines: independent of paths, timings and output text."""
        return "|".join(
            [self.rule, " ".join(self.command), self.option or "", self.value or ""]
        )
