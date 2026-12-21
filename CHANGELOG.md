# Changelog

## 0.1.0 (2026-12-21)

First release.

- Help parser for argparse, optparse, click/typer, clap, cobra and commander layouts: options,
  value kinds (int, float, duration, choice, path, string), choices, required markers and
  subcommands. Tested on help text captured from gh, uv, pip and mypy.
- Probes: unknown flag, one-letter typo of a real flag, `abc`/`nan`/`inf`/`1e999`/`-1` for
  numbers, an invalid choice, a missing input file, and the plain run (required options).
- Judged against the plain run: exit 0, or the same non-zero verdict for gate-style CLIs;
  crashes (Python, Rust, Go, Node, Java, Ruby, fatal signals); hangs with stdin closed;
  masked probes when the plain run fails, with the `--fill` that would unmask them.
- 11 rules with framework-specific fix hints; text, JSON and Markdown reports; baselines;
  `--fail-on`, `--ignore`, `--plan`; exit 2 when nothing could be probed.
- Safety defaults: scratch cwd and HOME, stdin closed, per-probe timeout with process-group
  kill, state-changing leaf commands skipped unless named.
- Evidence: docs/real-world.md (10 of 21 hand-found defect classes rediscovered blind; 3 new
  defects in our current releases; replayed findings in pip 24.0 and git 2.43.0).
