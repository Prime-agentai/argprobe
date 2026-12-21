#!/usr/bin/env python3
"""A strict CLI with a state-changing leaf (`delete`) next to a read-only one (`list`)."""

import argparse
import sys
from pathlib import Path

p = argparse.ArgumentParser(prog="risky", allow_abbrev=False)
sub = p.add_subparsers(dest="cmd", required=True)
sub.add_parser("list", help="list things").add_argument("--all", action="store_true")
sub.add_parser("delete", help="delete things").add_argument("--force", action="store_true")
args = p.parse_args()
if args.cmd == "delete":
    Path("deleted.marker").write_text("deleted\n")
print("ok")
sys.exit(0)
