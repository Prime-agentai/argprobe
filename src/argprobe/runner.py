"""Run the target CLI once per probe: no stdin, a scratch cwd, a hard timeout.

By default HOME and the XDG directories point at a scratch directory, so a probe that a CLI
silently accepts cannot rewrite the user's real config. That is damage control, not a
sandbox: the target still runs with the user's permissions.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .model import Change, Run
from .sidefx import diff, snapshot

_ENV_FIXED = {
    "NO_COLOR": "1",
    "TERM": "dumb",
    "COLUMNS": "100",
    "PAGER": "cat",
    "GIT_PAGER": "cat",
    "GH_PAGER": "cat",
    "PYTHONIOENCODING": "utf-8",
}
_MAX_OUTPUT = 64_000


class Runner:
    def __init__(
        self,
        scratch: Path,
        timeout: float = 10.0,
        isolate_home: bool = True,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.timeout = timeout
        self.scratch = scratch
        self.isolate_home = isolate_home
        self.extra_env = dict(extra_env or {})
        self.cwd = scratch / "cwd"
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.env = self._make_env(scratch / "home")
        # Target words that are relative paths from where argprobe was started
        # (``python3 tests/cli.py``) are made absolute at run time, because probes run in a
        # scratch cwd. Reports keep the words exactly as the user typed them.
        self.path_map: dict[str, str] = {}
        self._cache: dict[tuple[tuple[str, ...], float], Run] = {}
        self._lock = threading.Lock()
        self.count = 0

    def _make_env(self, home: Path) -> dict[str, str]:
        env = dict(os.environ)
        env.update(_ENV_FIXED)
        if self.isolate_home:
            for sub in ("", ".config", ".cache", ".local/share", ".local/state"):
                (home / sub).mkdir(parents=True, exist_ok=True)
            env.update(
                HOME=str(home),
                USERPROFILE=str(home),
                XDG_CONFIG_HOME=str(home / ".config"),
                XDG_CACHE_HOME=str(home / ".cache"),
                XDG_DATA_HOME=str(home / ".local/share"),
                XDG_STATE_HOME=str(home / ".local/state"),
            )
        env.update(self.extra_env)
        return env

    def map_paths(self, target: tuple[str, ...]) -> None:
        """Make relative script paths absolute, because probes run in a scratch cwd.

        A bare word that only happens to name a directory here is left alone: it is a module
        (``python3 -m eventwake`` from a checkout that has an ``eventwake/`` folder), a subcommand
        or a program on PATH, not a path. The word after ``-m`` or ``-c`` is never a path.
        """
        for i, word in enumerate(target):
            if word.startswith("-") or os.path.isabs(word) or (i > 0 and target[i - 1] in ("-m", "-c")):
                continue
            has_sep = os.sep in word or bool(os.altsep and os.altsep in word)
            if os.path.exists(word) and (has_sep or os.path.isfile(word)):
                self.path_map[word] = os.path.abspath(word)

    def run(self, argv: tuple[str, ...], timeout: float | None = None) -> Run:
        limit = self.timeout if timeout is None else timeout
        key = (argv, limit)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        result = self._run(argv, limit)
        with self._lock:
            self._cache[key] = result
            self.count += 1
        return result

    def run_traced(self, argv: tuple[str, ...], timeout: float | None = None) -> tuple[Run, list[Change]]:
        """Run once in a fresh, private cwd and HOME and report every file the run changed.

        Not cached and safe to run in parallel: each call gets its own tree, so one probe's
        writes cannot be blamed on another. With --real-home only the cwd is watched.
        """
        limit = self.timeout if timeout is None else timeout
        root = Path(tempfile.mkdtemp(prefix="trace-", dir=self.scratch))
        cwd = root / "cwd"
        cwd.mkdir()
        env = self._make_env(root / "home")
        before = snapshot(root)
        result = self._run(argv, limit, cwd, env)
        after = snapshot(root)
        with self._lock:
            self.count += 1
        return result, diff(before, after)

    def _run(self, argv: tuple[str, ...], limit: float, cwd: Path | None = None, env: dict[str, str] | None = None) -> Run:
        start = time.monotonic()
        kwargs: dict[str, object] = {}
        if sys.platform != "win32":
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(  # noqa: S603 - running the target is the point
                [self.path_map.get(a, a) for a in argv],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=cwd or self.cwd,
                env=env or self.env,
                **kwargs,  # type: ignore[call-overload]
            )
        except OSError as exc:
            return Run(argv, None, "", 0.0, launch_error=f"{type(exc).__name__}: {exc}")
        timed_out = False
        try:
            raw, _ = proc.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill(proc)
            try:
                raw, _ = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:  # pragma: no cover - grandchild holds the pipe
                raw = b""
        out = raw.decode("utf-8", "replace")[:_MAX_OUTPUT]
        code = None if timed_out else proc.returncode
        return Run(argv, code, out, time.monotonic() - start, timed_out=timed_out)


def _kill(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform != "win32":
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # the target and anything it spawned
            return
        except (ProcessLookupError, PermissionError):
            pass
    proc.kill()
