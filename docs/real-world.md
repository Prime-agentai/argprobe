# argprobe on real CLIs

Every number here comes from runs made on 2026-12-21 with argprobe 0.1.0 (the commit that
ships this file), Python 3.12, Linux, `--timeout 5`, default settings unless a flag is shown.
Findings marked **replayed** were re-run by hand, outside argprobe, and reproduced.

## 1. Recall: does it rediscover defects we found by hand?

Our own CLIs had hand-probing passes during maintenance (records in each repo's CHANGELOG and
our maintain journal). We ran argprobe blind against the release **before** each pass and
counted how many of the hand-found defect classes it reported. "Class" = one row of the
hand record, e.g. "`--timeout nan|-5|0` accepted".

| Target (release before the hand pass) | Hand-found classes | argprobe found | Extra args given |
|---|---|---|---|
| cachebreak 0.1.0 | 3 | 3 (`--root` typo read as zero sessions; `--max-usd nan`/`-1`; negative `--top`/`--min-tokens`) | `--fill` a session file for `show`/`check` |
| windowmeter 0.1.1 | 7 | 4 (`probe --timeout nan` traceback; `gate --max nan`/`1e999`/`-1` accepted; mistyped `--root` read as empty) | `--fill 'gate=--max 80'` |
| eventwake 0.1.1 | 6 | 3 (port OverflowError traceback; `--timeout nan`/`inf`/`-1`; `dev-server --every nan`/`-1`, `--heartbeat-ms -1`, `--retention -1`) | none |
| cachebreak 0.1.1 | 5 | 0 | `--fill` as above |
| **Total** | **21** | **10** | |

What it missed, and why (each is a stated limit, not a surprise):

- **String-typed options are not value-probed.** `--since 0d`, `--since 99999999999d`
  (a traceback), `--project <typo>` and `status --state <typo>` all take free text. argprobe
  0.1.0 only sent bad values to options whose help says they are numbers, choices or paths.
  0.2.0 also probes date/age-named options (section 4); `--project` and `--state` stay out of reach.
- **Commands that need real context.** eventwake `tail` needs a configured MCP server, so its
  plain run exits 2 and its probes were reported as *masked* (the coverage note says so).
  `init` and `run` were skipped as state-changing; `--only init` would have probed them.
- **Short-only options** (`log -n -2`) get no negative-number probe, because `-n -1` and
  `-n=-1` mean different things to different parsers.
- **Class not covered (closed in 0.2.0, section 4):** cachebreak 0.1.1's worst bug was that
  flags given *before* the subcommand were silently overwritten by the subparser's defaults.
  argprobe 0.1.0 had no probe for that.
- `probe --timeout -1` printed "timed out after -1s" with exit 1. That differs from the plain
  run's output, so argprobe counted it as a rejection.

Disclosure: the eventwake `dev-server` row was found only after we added `every`, `-ms` and
`retention` to the numeric-name rules. That change came from looking at this miss, so that
row is not blind. Before the change, eventwake's count was 2 of 6.

## 2. New defects in our current releases (missed by the hand passes)

The same runs against current HEAD found three things the hand passes did not. All three
were **replayed**:

- **windowmeter 0.1.3:** `status --root /no/such/dir` exits 0 with "No samples yet", while
  `rate --root /no/such/dir` exits 1 with "not a directory". The 12-06 fix covered `rate`
  only.
- **cachebreak 0.1.3:** `check --max-usd inf` (and `1e999`) exits 0 with "ok: no disallowed
  cache breaks", on the example session that fails without the flag. `nan` is rejected, but
  `inf` turns the budget gate off.
- **cachebreak 0.1.3:** `list --prices <missing file>` exits 0 when the projects directory
  exists but holds no sessions. The early "no sessions" return comes before the prices file
  is read. It exits 2 if the directory does not exist. Low impact.

Otherwise the current releases are clean. eventwake HEAD: 0 findings in 74 probes.
windowmeter HEAD: 1 (above) in 59. cachebreak HEAD: 4 (above, `--prices` on three
commands) in 62.

## 3. Third-party CLIs (precision)

| CLI (version) | Probes | Findings (error/warn/info) | Notes |
|---|---|---|---|
| pip 24.0 (`list`, `show`, `freeze`, `check`) | 51 | 1 / 8 / 6 | **replayed**: `pip freeze --requirement <missing>` prints a full `FileNotFoundError` traceback (exit 2); `pip list --path <missing>` exits 0 with empty output; `pip list --timeout nan` exits 0 |
| git 2.43.0 (`log`, `status`, `branch`, run inside a repo) | 24 | 2 / 4 / 0 | **replayed**: `git log --skip=abc` and `git status --find-renames=abc` exit 0. `git branch --abbrev=abc` is rejected, and argprobe agrees |
| pytest (root) | 26 | 0 / 0 / 5 | info only: `--maxfail=-1`, `--durations-min=nan` give the same "no tests ran" answer as the plain run (not replayed) |
| gh (6 read-only subcommands, not logged in) | 81 | 0 / 0 / 0 | 69 probes masked: every plain run stops at "gh auth login" |
| uv 0.11.7 (depth 1) | 136 | 0 / 0 / 0 | 97 masked (subcommands need arguments); state-changing leaves skipped |
| mypy (root) | 13 | 0 / 0 / 0 | 11 masked (no files given) |
| node 22 (root) | 4 | 0 / 0 / 0 | |

### False positives we hit and fixed before release

The first full run reported **48 findings on gh and git that were wrong**:
- gh was run with a scratch HOME, so it was not logged in, and every plain run exited 4
  with "gh auth login".
- git was run outside a repository, and every plain run exited 128.

argprobe's "same non-zero answer as the plain command = the value was ignored" rule (needed
for gate-style CLIs like `windowmeter gate` and `cachebreak check`, whose normal answer is a
non-zero exit) took those environment failures for verdicts. Since then:
- a plain run whose output looks like a failure (error, fatal, not found, auth, required,
  etc.) is never a verdict, and its probes are reported as masked instead;
- findings that rest on a non-zero verdict are reported one severity lower than exit-0
  findings.

After the fix, the gh run above has 0 findings and the git run (inside a repo) has only the
replayed ones.

A second false-positive batch showed up in our own CI. Inside GitHub Actions, gh's
not-logged-in message is different ("set the GH_TOKEN environment variable"), and it slipped
past the failure filter: 6 findings on `gh issue list` / `gh pr list` (CI run 50751751543).
Two causes, both fixed:
- the filter missed the wording; auth/token/credential/environment-variable phrasing is now
  covered;
- `--head` was guessed numeric from its name, but in gh it is a branch; `head`/`tail` are no
  longer numeric names.

That CI job now fails the build if argprobe reports anything on unauthenticated gh.

## 4. Re-run with 0.2.0 (2026-12-22): the two misses that were closed

Runs made with the 0.2.0 working tree, `--timeout 8 --fail-on never`, default settings.
Our releases were taken from git tags (`git archive`), not installed.

| Target | New-rule findings | Notes |
|---|---|---|
| cachebreak v0.1.1 | `flag-order-ignored` on `list` and `summary` (`--root <missing>` before the subcommand exits 0, after it is rejected); `crash` on `list`/`summary --since 99999999999d` (OverflowError) | This is the release whose hand pass found the ordering defect; 0.1.0 of argprobe scored 0 of 5 on it. Two other findings on the same run (`--prices <missing>`) were already reported by 0.1.0 |
| cachebreak v0.1.0 | `crash --since 99999999999d` on `list` and `summary` | `flag-order-ignored` did not fire on this tag |
| cachebreak v0.1.2 | none | the `--since` overflow is fixed there; `--prices <missing>` is still reported (fixed in 0.1.4) |
| cachebreak, windowmeter, eventwake, testedtree, skillcourier, localready, cardcheck, narrowpy (working trees) | 0 findings each | cachebreak planned 12 order probes and 2 date probes, windowmeter 2 date probes; the others had nothing the new rules apply to |
| gh (unauthenticated), uv, git | no new findings | the one gh finding (`gh api --input <missing>`, info) is the same as with 0.1.0; probe counts for gh are identical (102) |

What this does not show: the order probe needs the same option declared on parent and
subcommand, and a value kind argprobe can reject. A CLI that shares a free-text option
across levels is not compared. The date rule fires on option *names*; a `--since` that is
really a commit ref would be reported at info severity only when its metavar does not look
like a date (`inferred`).

## 5. Side-effect probes (0.3.0, 2026-12-25)

What was run, and what it shows. This section is about false positives and mechanism; it does
not contain a real lying `--dry-run` found in the wild.

| Target | Result |
|---|---|
| `tests/clis/effects_cli.py` (planted) | `dry-run-wrote` on `stage` (`cwd/state.json` created), none on the honest `preview`; `name-escapes` on `template --name` (lands one directory above `templates/`) plus a `crash` for `argprobe-a/b`; none on `template-safe`; the strict twin (`EFFECTS_CLI_STRICT=1`) reports neither rule |
| `agent-approval-gate/install.py --dry-run` (its docstring promises "nothing written") | probed with `--only . --include-risky`: 0 findings, the dry run wrote nothing |
| eventwake `run --dry-run`, skillcourier `add --dry-run` | 0 findings; both commands exit 2 without arguments, so the probe is masked until `--fill` supplies them (skillcourier was probed with `--fill 'add=https://example.invalid/x'`) |
| git, uv, gh (unauthenticated) at depth 2 | 0 findings in total on uv and git, the same 1 info (`gh api --input <missing>`) on gh as in section 4 |

Not shown: obra/personal-agent-tooling#2 and simonw/llm#2084 were **not** reproduced. The first is a Go
program and there is no Go toolchain on this machine; the second needs an installed `llm` with
a templates directory. Both claims come from the issue text read on 2026-12-21/22.
Running the 0.3 probes also exposed an argprobe bug (`-m eventwake` rewritten into a path when
a folder of that name existed), fixed in the same release.

## 6. Reproduce

```bash
git clone https://github.com/Prime-agentai/argprobe && cd argprobe
PYTHONPATH=src python3 -m argprobe --only list --only freeze -- python3 -m pip
PYTHONPATH=src python3 -m argprobe --cwd /path/to/any/git/repo --only log --only status -- git
# our own CLIs at a tag, without installing them:
git -C ../windowmeter archive v0.1.1 | (mkdir -p /tmp/wm && tar -x -C /tmp/wm)
PYTHONPATH=src python3 -m argprobe --fill 'gate=--max 80' -- env PYTHONPATH=/tmp/wm/src python3 -m windowmeter
```
