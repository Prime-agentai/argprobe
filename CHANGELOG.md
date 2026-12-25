# Changelog

## 0.3.0 (2026-12-25)

Side-effect probes: argprobe now diffs a scratch tree around a run, not only its exit code.

- `dry-run-wrote` (error): a command run with `--dry-run` / `--dryrun` / `--simulate` / `--no-act`
  / `--noop` that creates, modifies or deletes a file in its private cwd or HOME. Only
  empty-directory creation is downgraded to warn; bytecode and `~/.cache` are ignored.
  (obra/personal-agent-tooling#2: `config set ... --dry-run` returned ok and wrote config.json.)
- `name-escapes` (warn): `--save ../argprobe-escape` and its siblings (`--name`, `--slug`,
  `--label`, `--profile`, `--template`, `--alias`, `--filename`, `--id`) judged against where
  `--save argprobe-ok` lands; reported only when the ordinary name wrote a file and the escape
  wrote somewhere else. `argprobe-a/b` is judged for crashes. (simonw/llm#2084.)
- `Runner.run_traced`: one fresh cwd and HOME per call, safe in parallel. `--no-side-effects` turns
  both probes off; they are also off with `--cwd`.
- Fix: a bare word that only matched a directory in the current folder was rewritten into an
  absolute path (`python3 -m eventwake` from a checkout containing `eventwake/` failed with
  "No module named /abs/path/eventwake"). Words after `-m`/`-c` and bare directory names are
  now left alone.
- 15 rules (was 13); planted-defect fixture `tests/clis/effects_cli.py` with a strict twin; 12 new tests.

## 0.2.0 (2026-12-22)

Two defect classes 0.1.0 listed as misses.

- `bad-date-accepted` (warn): options named `--since`, `--until`, `--before`, `--after`,
  `--older-than`, `--ago`, `--date`, `--within`, `--duration` ... that take free text get
  `argprobe-not-a-date`. Also sent, judged for crashes only: `0d`, `99999999999d`, `9999-99-99`
  (accepting them is not a finding; a traceback is).
- `flag-order-ignored` (error): when a subcommand declares an option its parent also declares,
  the same bad value is sent before the subcommand. Rejected after it but accepted before it
  means the subcommand's default overwrote the global value (cachebreak 0.1.1's worst bug).
  The finding's replay is the before-the-subcommand command.
- Evidence (docs/real-world.md section 4): blind on cachebreak 0.1.1 the new probes report the
  `--root` ordering defect and `--since 99999999999d` OverflowError (0 of 5 before); no new
  findings on gh, uv, git, nor on current cachebreak, windowmeter, eventwake, testedtree,
  skillcourier, localready, cardcheck, narrowpy.
- 13 rules (was 11); 4 new tests plus a planted-defect fixture CLI (`tests/clis/order_cli.py`).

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
