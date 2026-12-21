#!/usr/bin/env python3
"""A deliberately sloppy CLI with a hand-rolled argument loop.

Each defect mirrors one seen in a real agent-written CLI (AXI issue #229 and our own
maintain passes): unknown flags dropped, a typo'd flag running an unfiltered query,
int() without validation, float() accepting nan, a choice that is never checked, a
missing config file read as empty, a retry loop that never ends on -1, and a usage line
that promises a required option nobody checks.
"""

import json
import sys

ROOT_HELP = """usage: sloppy [-h] {search,export,status} ...

A sloppy notes CLI.

positional arguments:
  {search,export,status}
    search              search notes
    export              export notes
    status              show status

options:
  -h, --help            show this help message and exit
"""

SEARCH_HELP = """usage: sloppy search [-h] [--query QUERY] [--limit N] [--state {open,closed}]

options:
  -h, --help            show this help message and exit
  --query QUERY         text to match
  --limit N             maximum results
  --state {open,closed}
                        filter by state
"""

EXPORT_HELP = """usage: sloppy export [-h] --out FILE [--format {json,csv}] [--retries N] [--ratio FLOAT] [--config FILE]

options:
  -h, --help            show this help message and exit
  --out FILE            where to write the export
  --format {json,csv}   output format
  --retries N           retries on failure
  --ratio FLOAT         sample ratio
  --config FILE         config file to read
"""

STATUS_HELP = """usage: sloppy status [-h] [--verbose]

options:
  -h, --help            show this help message and exit
  --verbose             more output
"""

NOTES = [{"text": "alpha", "state": "open"}, {"text": "beta", "state": "closed"}]


def parse(argv):
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            opts["help"] = True
        elif a.startswith("--") and i + 1 < len(argv) and not argv[i + 1].startswith("--"):
            opts[a[2:]] = argv[i + 1]
            i += 1
        elif a.startswith("--"):
            opts[a[2:]] = True
        i += 1
    return opts


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(ROOT_HELP)
        return 0
    cmd, rest = argv[0], argv[1:]
    opts = parse(rest)
    if cmd == "search":
        if opts.get("help"):
            print(SEARCH_HELP)
            return 0
        limit = int(opts.get("limit", 10))  # traceback on 'abc'; '-1' slices off the last note
        state = opts.get("state")  # never checked against {open,closed}
        query = opts.get("query", "")
        hits = [n for n in NOTES if query in n["text"] and (state is None or n["state"] == state)]
        print(json.dumps(hits[:limit]))
        return 0
    if cmd == "export":
        if opts.get("help"):
            print(EXPORT_HELP)
            return 0
        fmt = opts.get("format", "json")
        if fmt not in ("json", "csv"):
            print(f"sloppy: error: --format must be json or csv, not {fmt!r}", file=sys.stderr)
            return 2
        retries = int(float(opts.get("retries", 1)))
        if retries < 0:
            while True:  # "retry forever" was never meant to be reachable from the CLI
                pass
        ratio = float(opts.get("ratio", 1.0))  # nan and inf sail through
        config = {}
        try:
            with open(opts.get("config", "sloppy.json")) as fh:
                config = json.load(fh)
        except FileNotFoundError:
            pass  # a typo'd path becomes an empty config
        print(f"exported {len(NOTES)} notes as {fmt} (ratio={ratio}, config keys={len(config)})")
        return 0
    if cmd == "status":
        if opts.get("help"):
            print(STATUS_HELP)
            return 0
        print("ok")
        return 0
    print(f"sloppy: unknown command {cmd!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
