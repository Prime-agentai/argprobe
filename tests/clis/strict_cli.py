#!/usr/bin/env python3
"""The same notes CLI written with argparse and validators: argprobe should find nothing."""

import argparse
import json
import math
import sys
from pathlib import Path

NOTES = [{"text": "alpha", "state": "open"}, {"text": "beta", "state": "closed"}]


def positive_int(text):
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {value}")
    return value


def ratio(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a number, got {text!r}") from None
    if not math.isfinite(value) or not 0 < value <= 1:
        raise argparse.ArgumentTypeError(f"must be in (0, 1], got {text!r}")
    return value


def existing_file(text):
    if not Path(text).is_file():
        raise argparse.ArgumentTypeError(f"no such file: {text}")
    return text


def build():
    p = argparse.ArgumentParser(prog="strict", allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="search notes", allow_abbrev=False)
    s.add_argument("--query", default="")
    s.add_argument("--limit", type=positive_int, default=10, metavar="N")
    s.add_argument("--state", choices=["open", "closed"])
    e = sub.add_parser("export", help="export notes", allow_abbrev=False)
    e.add_argument("--out", required=True, metavar="FILE")
    e.add_argument("--format", choices=["json", "csv"], default="json")
    e.add_argument("--retries", type=positive_int, default=1, metavar="N")
    e.add_argument("--ratio", type=ratio, default=1.0, metavar="FLOAT")
    e.add_argument("--config", type=existing_file, metavar="FILE")
    st = sub.add_parser("status", help="show status", allow_abbrev=False)
    st.add_argument("--verbose", action="store_true")
    return p


def main(argv):
    args = build().parse_args(argv)
    if args.cmd == "search":
        hits = [n for n in NOTES if args.query in n["text"] and (args.state is None or n["state"] == args.state)]
        print(json.dumps(hits[: args.limit]))
    elif args.cmd == "export":
        print(f"exported {len(NOTES)} notes as {args.format} to {args.out}")
    else:
        print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
