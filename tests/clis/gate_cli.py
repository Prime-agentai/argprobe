#!/usr/bin/env python3
"""A gate whose normal answer is a non-zero exit (3 = "unknown, no data yet").

`--max` is typed float, so argparse lets nan/inf through: the gate then gives the same
verdict for any budget. `--window` is validated. The plain command exits 3, which is a
verdict, not an argument error, so argprobe must still judge the probes against it.
"""

import argparse
import sys

p = argparse.ArgumentParser(prog="gate", allow_abbrev=False)
p.add_argument("--max", type=float, default=80.0, metavar="PERCENT", help="close above this usage")
p.add_argument("--window", choices=["five_hour", "seven_day"], default="five_hour")
args = p.parse_args()
print(f"gate: {args.window} window unknown (no sample yet)")
sys.exit(3)
