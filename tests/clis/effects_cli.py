#!/usr/bin/env python3
"""Side-effect defects argprobe 0.3 looks for, planted in an argparse CLI.

* ``stage --dry-run`` writes ``state.json`` anyway (obra/personal-agent-tooling#2).
* ``preview --dry-run`` is honest.
* ``template --name`` joins the name onto the templates directory without checking it, so
  ``../x`` lands one level up and ``a/b`` is a FileNotFoundError (simonw/llm#2084).
* ``template-safe --name`` rejects separators and ``..``.

With EFFECTS_CLI_STRICT=1 the two defects are fixed.
"""

import argparse
import os
import sys
from pathlib import Path

STRICT = os.environ.get("EFFECTS_CLI_STRICT") == "1"


def safe_name(text):
    if "/" in text or "\\" in text or ".." in text:
        raise argparse.ArgumentTypeError(f"{text!r} is not a plain name (no '/', backslash or '..')")
    return text


def templates_dir():
    home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = home / "effects-cli" / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def build():
    p = argparse.ArgumentParser(prog="effects", allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage", help="stage the work", allow_abbrev=False)
    s.add_argument("--dry-run", action="store_true", help="show what would happen")
    v = sub.add_parser("preview", help="preview the work", allow_abbrev=False)
    v.add_argument("--dry-run", action="store_true", help="show what would happen")
    t = sub.add_parser("template", help="save a template", allow_abbrev=False)
    t.add_argument("--name", metavar="NAME", type=safe_name if STRICT else str, help="template name")
    u = sub.add_parser("template-safe", help="save a template, validated", allow_abbrev=False)
    u.add_argument("--name", metavar="NAME", type=safe_name, help="template name")
    return p


def main(argv):
    args = build().parse_args(argv)
    if args.cmd == "stage":
        if args.dry_run and STRICT:
            print("would write state.json")
            return 0
        Path("state.json").write_text("{}")  # the dry run forgot to stop here
        print("would write state.json" if args.dry_run else "wrote state.json")
    elif args.cmd == "preview":
        print("would do the work" if args.dry_run else "did the work")
    else:
        name = args.name or "default"
        (templates_dir() / f"{name}.yaml").write_text("prompt: hi\n")
        print(f"saved {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
