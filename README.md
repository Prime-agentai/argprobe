# argprobe

**Find the arguments your CLI silently accepts before an agent does.** argprobe reads any
CLI's `--help`, then runs it with unknown flags, one-letter typos, `abc`/`nan`/`1e999`/`-1`
for numbers, invalid choices and missing files. It reports every one that exited 0, crashed
or hung, as a one-line command you can replay.

```text
$ argprobe -- sloppy        # the bundled tests/clis/sloppy_cli.py; output trimmed
ERROR  unknown-flag-accepted    sloppy search --argprobe-no-such-flag
       exit 0: '[{"text": "alpha", "state": "open"}, {"text": "beta", "state": "closed"}]'
       fix: use parse_args(), not parse_known_args(), and do not catch SystemExit
ERROR  crash                    sloppy search --limit abc
       --limit abc -> ValueError: invalid literal for int() with base 10: 'abc' (also crashes on: nan, 1e999)
ERROR  invalid-choice-accepted  sloppy search --state argprobe-not-a-choice
       exit 0: '[]'
ERROR  hang                     sloppy export --retries -1
       --retries -1: still running after 10s
WARN   missing-file-accepted    sloppy export --config argprobe-missing/nope.json
       exit 0: 'exported 2 notes as json (ratio=1.0, config keys=0)'
```

Agents call CLIs millions of times a day and read exit 0 as "done". When `--querry x`
returns an unfiltered result with exit 0, or `--transparency transparnt` reports success and
changes nothing, the agent moves on with a wrong belief. That is
[AXI issue #229](https://github.com/kunchenguid/axi/issues/229): the "unknown flags fail
loud" principle "held only where someone built the check by hand". argprobe is the check you
run from outside, in any language, in CI.

- **Any language, zero config.** It reads the help layouts of argparse, optparse,
  click/typer, clap, cobra and commander, and needs no source code.
- **Replayable.** Every finding is the exact command that showed it.
- **Zero dependencies.** Python 3.10+ standard library only.
- **Real evidence.** Run blind against our own CLIs' old releases, it rediscovered 10 of the
  21 defect classes we had found by hand, and it found 3 more in their current releases.
  It also found replayable defects in pip 24.0 and git 2.43.0. Misses and false positives
  are in [docs/real-world.md](docs/real-world.md).

## Quickstart (30 seconds)

```bash
# run straight from GitHub with uv, nothing to set up
uvx --from git+https://github.com/Prime-agentai/argprobe argprobe -- pip list
uvx --from git+https://github.com/Prime-agentai/argprobe argprobe -- mycli
```

See it catch things on the bundled sloppy CLI:

```bash
git clone https://github.com/Prime-agentai/argprobe && cd argprobe
PYTHONPATH=src python3 -m argprobe -- python3 tests/clis/sloppy_cli.py    # 9 errors, exit 1
PYTHONPATH=src python3 -m argprobe --fill 'export=--out x.json' -- python3 tests/clis/strict_cli.py   # clean, exit 0
```

To keep it on PATH: `uv tool install git+https://github.com/Prime-agentai/argprobe`.

## How it works

```mermaid
flowchart LR
    A["mycli --help"] --> B["help parser<br/>argparse · click · clap · cobra · commander · optparse"]
    B --> C["command tree<br/>options · kinds · choices · required"]
    C --> D["probe plan<br/>unknown flag · typo · abc/nan/1e999/-1<br/>bad choice · missing file"]
    D --> E["runner<br/>stdin closed · scratch cwd + HOME · timeout"]
    E --> F["judge vs the plain run<br/>accepted · rejected · crash · hang · help · masked"]
    F --> G["report<br/>text · JSON · Markdown · baseline · exit code"]
```

For every command it runs the plain command first. Each probe is then judged against that
run:
- **accepted**: exit 0. For gate-style CLIs whose normal answer is non-zero, also the same
  exit code and output as the plain run.
- **rejected**: a usage error.
- **crash**: a traceback, panic or fatal signal.
- **hang**: still running at the timeout while the plain run returns.
- **help**: the help screen was printed instead.

When the plain run itself fails (missing arguments, not logged in, wrong directory), a
rejection proves nothing. argprobe reports those probes as **masked** and tells you which
`--fill` would unmask them, instead of calling it a pass.

## Rules

| Rule | Default | What it means |
|---|---|---|
| `unknown-flag-accepted` | error | `--argprobe-no-such-flag` exits 0: the flag was dropped and the command ran |
| `typo-flag-accepted` | error | `--querry` (a one-letter typo of a real flag) exits 0 |
| `invalid-choice-accepted` | error | a value outside `{a,b}` / `[possible values: ...]` exits 0 |
| `non-number-accepted` | error | `abc` for a numeric option exits 0 |
| `required-not-enforced` | error | help marks an option required; the command exits 0 without it |
| `crash` | error | a probe produced a traceback, panic or fatal signal |
| `hang` | error | a probe kept running past the timeout with stdin closed |
| `non-finite-accepted` | warn | `nan` / `inf` / `1e999` for a numeric option exits 0 |
| `missing-file-accepted` | warn | an input path that does not exist exits 0 |
| `unknown-flag-unnamed` | warn | the error for an unknown flag does not name the flag |
| `bad-date-accepted` | warn | a non-date for a `--since`/`--before`-style option exits 0 |
| `flag-order-ignored` | error | an option given before the subcommand is accepted, but rejected after it (the subcommand's default overwrote it) |
| `dry-run-wrote` | error | a command run with `--dry-run` created, changed or deleted a file in its scratch cwd/HOME (a dry run that only creates empty directories is warn) |
| `name-escapes` | warn | `--save ../argprobe-escape` (or `--name`, `--slug`, `--template` ...) wrote outside the directory where `--save argprobe-ok` writes |
| `negative-accepted` | info | `-1` for a count/limit/timeout-style option exits 0 |

### Side-effect probes (0.3)

Two rules look at what a run *changed*, not only how it exited. Each of these probes runs in
its own private cwd and HOME and the tree is compared before and after, so parallel probes
cannot blame each other.
- `dry-run-wrote`: every command that declares `--dry-run` (or `--dryrun`, `--simulate`,
  `--no-act`, `--noop`) is run with it. Any file created, modified or deleted is a finding;
  bytecode and `~/.cache` are ignored. The command still has to get past its own required
  arguments, so use `--fill`, or the probe finds nothing and the command shows as masked.
- `name-escapes`: for string options named `--save`, `--name`, `--slug`, `--label`,
  `--profile`, `--template`, `--alias`, `--filename` or `--id`, argprobe writes once with
  `argprobe-ok` and once with `../argprobe-escape`. Only if the first run wrote a file (so the
  directory is known) and the second landed in a different directory is it reported. A third run
  with `argprobe-a/b` is judged for crashes only.
- Neither runs with `--cwd` (your real directory would be the "scratch" tree) or
  `--no-side-effects`. With `--real-home` only the cwd is watched.
- Commands named like `deploy` or `sync` are still skipped unless you pass `--only` or
  `--include-risky`: a dry run that lies is the one that would really run.

A finding is reported one severity lower in two cases:
- the option's type was guessed from its name (`--limit LIMIT`) rather than declared
  (`--limit int`);
- the evidence is "same non-zero answer as the plain run" rather than exit 0.

`argprobe --list-rules` prints the reasoning. Each finding carries a fix hint for the
detected framework (`click.Choice`, `IntRange`, `value_parser`, ...).

## Use it in CI

```yaml
# .github/workflows/cli-contract.yml
- uses: astral-sh/setup-uv@v6
- run: uvx --from git+https://github.com/Prime-agentai/argprobe argprobe --format markdown -- ./mycli >> "$GITHUB_STEP_SUMMARY"
```

Adopting it on a CLI that already has findings:

```bash
argprobe --write-baseline .argprobe.json -- mycli   # record today's findings
argprobe --baseline .argprobe.json -- mycli         # CI: fail only on new ones
```

Exit codes:
- `0`: nothing at or above `--fail-on` (default `error`).
- `1`: findings at or above `--fail-on`.
- `2`: cannot probe (the command was not found, its `--help` is unreadable, or nothing was
  probed). That is never a pass.

## Options that matter

| Flag | Use |
|---|---|
| `--only 'issue list'` / `--skip SUB` | choose subcommand paths (repeatable) |
| `--fill 'search=hello'` | arguments a subcommand needs to get past its required positionals (`.=` for the root) |
| `--depth N`, `--max-commands N`, `--max-probes N` | bound the walk |
| `--timeout S`, `--jobs N` | per-probe timeout (default 10 s), parallelism (default 4) |
| `--cwd DIR`, `--real-home` | run in a real directory / with your real HOME (default: scratch for both) |
| `--no-side-effects` | skip the `--dry-run` and name-escape probes |
| `--include-risky` | also probe leaves named like `delete`, `deploy`, `publish`, `run`, `init` |
| `--plan` | read `--help` and print every probe without running any |
| `--json`, `--format markdown`, `--fail-on`, `--ignore RULE` | output and gating |

## Safety

argprobe **executes the target**, once per probe. When a flag is silently accepted, the
command really runs, and that run is the defect being shown. The default precautions:
- stdin is closed, so prompts cannot hang it;
- the cwd and HOME/XDG directories are empty scratch directories, so ignored flags cannot
  rewrite your config;
- every probe has a hard timeout, and on POSIX the whole process group is killed;
- leaf commands whose names suggest state changes (`delete`, `publish`, `deploy`, `run`,
  `init`, `sync`, `upgrade` and about 60 more) are skipped unless you name them with `--only`
  or pass `--include-risky`.

These precautions are not a sandbox: the target still runs with your permissions. Point
argprobe at read-only commands, or run it in a container, when the CLI can touch real
systems. `--plan` shows exactly what would run.

## Limits (measured in [docs/real-world.md](docs/real-world.md))

- Free-text options are probed only when the name says "date or age" (`--since`, `--before`,
  `--older-than`, ...). `--project <typo>` and other names are not.
- Options declared only in code, never in `--help`, are invisible to it.
- The flag-order probe covers an option declared on both the parent and the subcommand with a
  value kind argprobe can reject (number, choice, input path); other shapes are not compared.
- Commands that need real context (a server, a login, a repo) are masked until you give
  that context with `--fill`, `--cwd` or `--real-home`.

## Roadmap

- Dry-run probes for Go and Node CLIs we have not built yet (the obra/personal-agent-tooling#2 reproduction needs the Go binary).
- Short-option negative probes using the parser style to pick `-n-1` vs `-n -1`.
- `argprobe.toml` for per-command fills and ignores, and a reusable GitHub Action.
- An AXI conformance profile (structured errors, no prompts, exit codes) for the AXI catalog.

## License

MIT. Built by [Prime-agentai](https://github.com/Prime-agentai). Inspired by the AXI
principles ([kunchenguid/axi](https://github.com/kunchenguid/axi)); no AXI code is used.
