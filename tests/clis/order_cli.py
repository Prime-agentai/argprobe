#!/usr/bin/env python3
"""Two defects argprobe 0.1 could not see, planted in an argparse CLI.

* ``--root`` is declared on the parent parser and again on each subparser. argparse lets the
  sub-parser's default overwrite a value given before the subcommand, so ``order --root X report``
  silently reads the default root. (The cachebreak 0.1.1 defect.)
* ``report --since`` takes free text: garbage is dropped and ``0d`` divides by zero.

With ORDER_CLI_STRICT=1 both are fixed, which is what a good version looks like.
"""

import argparse
import os
import re
import sys
from pathlib import Path

STRICT = os.environ.get("ORDER_CLI_STRICT") == "1"


def parse_since(text):
    m = re.fullmatch(r"(\d+)([dh])", text)
    if m and int(m.group(1)) > 0:
        return int(m.group(1)) * (24 if m.group(2) == "d" else 1)
    if STRICT:
        raise argparse.ArgumentTypeError(f"cannot read {text!r}: use a positive count and d or h, e.g. 7d")
    if m:
        return 24 / int(m.group(1))  # ZeroDivisionError on 0d
    return None  # garbage quietly means "no filter"


def build():
    p = argparse.ArgumentParser(prog="order", allow_abbrev=False)
    p.add_argument("--root", metavar="PATH", help="project directory to read")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report", help="summarise recent activity", allow_abbrev=False)
    r.add_argument("--root", metavar="PATH", help="project directory to read",
                   **({"default": argparse.SUPPRESS} if STRICT else {"default": "."}))
    r.add_argument("--since", metavar="SINCE", type=parse_since if STRICT else str, help="only activity newer than this, e.g. 7d")
    s = sub.add_parser("status", help="show status", allow_abbrev=False)
    s.add_argument("--verbose", action="store_true", help="more output")
    return p


def main(argv):
    args = build().parse_args(argv)
    root = getattr(args, "root", None) or "."
    if not Path(root).is_dir():
        print(f"order: error: no such directory: {root}", file=sys.stderr)
        return 1
    if args.cmd == "report":
        hours = parse_since(args.since) if args.since and not STRICT else args.since
        print(f"report for {root}: window {hours}")
    else:
        print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
