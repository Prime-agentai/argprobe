"""Render a Report as text (terminal), JSON (machines) or Markdown (PR comments, step summaries)."""

from __future__ import annotations

import json
import shlex
from collections import Counter

from . import __version__
from .model import Finding
from .probes import Report
from .rules import RULES, fix_hint


def replay(argv: tuple[str, ...]) -> str:
    return shlex.join(argv)


def _style_of(report: Report, f: Finding) -> str:
    for c in report.commands:
        if c.spec.path == f.command:
            return c.spec.style
    return "unknown"


def coverage_notes(report: Report) -> list[str]:
    notes: list[str] = []
    for c in report.commands:
        label = " ".join(report.target + c.spec.path)
        if c.skipped:
            notes.append(f"skipped `{label}`: {c.skipped}")
        elif c.baseline == "rejected" and c.masked:
            notes.append(
                f"`{label}` exits {c.baseline_code} with no arguments, so {c.masked} rejection(s) may be "
                f"that error rather than a real check; pass real arguments with --fill '{' '.join(c.spec.path) or '.'}=...'"
            )
        elif c.spec.options == [] and not c.spec.subcommands:
            notes.append(f"`{label}`: no options found in --help (only the unknown-flag probe ran)")
    if report.truncated:
        notes.append("probe budget reached: some commands were not probed (raise --max-probes)")
    return notes


def summary_counts(findings: list[Finding]) -> dict[str, int]:
    c = Counter(f.severity for f in findings)
    return {"error": c["error"], "warn": c["warn"], "info": c["info"]}


def to_text(report: Report, suppressed: int = 0, color: bool = False) -> str:
    def paint(s: str, code: str) -> str:
        return f"\033[{code}m{s}\033[0m" if color else s

    sev_color = {"error": "31;1", "warn": "33", "info": "2"}
    target = " ".join(report.target)
    if report.launch_error:
        return f"argprobe: cannot run `{target}`: {report.launch_error}\n"
    probed = [c for c in report.commands if not c.skipped]
    styles = sorted({c.spec.style for c in probed if c.spec.style != "unknown"}) or ["unknown"]
    n_opts = sum(len(c.spec.options) for c in probed)
    out = [
        f"argprobe {__version__}: `{target}` ({'/'.join(styles)} help, {len(probed)} command(s), "
        f"{n_opts} option(s), {report.probes} probes, {report.seconds:.1f}s)",
        "",
    ]
    if report.planned:
        out.append("Planned probes (--plan: nothing below was run):")
        for p in report.planned:
            out.append(f"  {p.kind:8} {replay(p.argv)}")
        out.append("")
    for f in report.findings:
        sev = paint(f"{f.severity.upper():5}", sev_color[f.severity])
        out.append(f"{sev}  {f.rule:24} {replay(f.argv)}")
        out.append(f"       {f.detail}")
        hint = fix_hint(f.rule, _style_of(report, f))
        if hint:
            out.append(paint(f"       fix: {hint}", "2"))
    if report.findings:
        out.append("")
    for n in coverage_notes(report):
        out.append(f"note: {n}")
    counts = summary_counts(report.findings)
    tail = f"{counts['error']} error(s), {counts['warn']} warning(s), {counts['info']} info"
    if suppressed:
        tail += f"; {suppressed} known finding(s) suppressed by the baseline"
    if not report.planned:
        out.append(tail + (". Every finding replays as the command shown." if report.findings else "."))
    return "\n".join(out).rstrip() + "\n"


def to_json(report: Report, suppressed: int = 0) -> str:
    data = {
        "tool": "argprobe",
        "version": __version__,
        "target": list(report.target),
        "probes": report.probes,
        "runs": report.runs,
        "seconds": round(report.seconds, 2),
        "launch_error": report.launch_error,
        "truncated": report.truncated,
        "summary": summary_counts(report.findings),
        "suppressed": suppressed,
        "commands": [
            {
                "path": list(c.spec.path),
                "style": c.spec.style,
                "options": len(c.spec.options),
                "subcommands": c.spec.subcommands,
                "baseline": c.baseline,
                "baseline_exit": c.baseline_code,
                "probes": c.probes,
                "masked": c.masked,
                "skipped": c.skipped,
            }
            for c in report.commands
        ],
        "findings": [
            {
                "rule": f.rule,
                "severity": f.severity,
                "command": list(f.command),
                "option": f.option,
                "value": f.value,
                "detail": f.detail,
                "exit_code": f.exit_code,
                "argv": list(f.argv),
                "replay": replay(f.argv),
                "fingerprint": f.fingerprint,
                "fix": fix_hint(f.rule, _style_of(report, f)),
            }
            for f in report.findings
        ],
        "planned": [{"kind": p.kind, "argv": list(p.argv)} for p in report.planned],
        "notes": coverage_notes(report),
    }
    return json.dumps(data, indent=2) + "\n"


def to_markdown(report: Report, suppressed: int = 0) -> str:
    target = " ".join(report.target)
    counts = summary_counts(report.findings)
    lines = [
        f"### argprobe: `{target}`",
        "",
        f"{report.probes} probes over {sum(1 for c in report.commands if not c.skipped)} command(s): "
        f"**{counts['error']} error(s)**, {counts['warn']} warning(s), {counts['info']} info"
        + (f", {suppressed} suppressed by baseline" if suppressed else ""),
        "",
    ]
    if report.findings:
        lines += ["| Severity | Rule | Replay | What happened |", "|---|---|---|---|"]
        for f in report.findings:
            cell = f.detail.replace("|", "\\|")
            lines.append(f"| {f.severity} | `{f.rule}` | `{replay(f.argv)}` | {cell} |")
        lines.append("")
    for n in coverage_notes(report):
        lines.append(f"- note: {n}")
    return "\n".join(lines).rstrip() + "\n"


def rules_text() -> str:
    out = []
    for r in RULES.values():
        out.append(f"{r.id} ({r.severity})")
        out.append(f"  {r.title}")
        out.append(f"  why: {r.why}")
    return "\n".join(out) + "\n"
