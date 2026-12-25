"""Before/after snapshots of a scratch tree: what did one run of the target change?

Used by the side-effect probes (``dry-run-wrote``, ``name-escapes``). Stdlib only, never
follows symlinks, and hashes small files so a rewrite with the same size is still seen.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
from pathlib import Path

from .model import Change

_HASH_LIMIT = 1_000_000

# Paths a dry run may legitimately touch: interpreter bytecode and the XDG cache directory.
# A cache warmed by a preview is not the preview changing the user's data.
_BENIGN = ("*/__pycache__", "*/__pycache__/*", "*.pyc", "home/.cache", "home/.cache/*")

Snapshot = dict[str, tuple[bool, int, str]]


def snapshot(root: Path) -> Snapshot:
    out: Snapshot = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                st = os.lstat(full)
            except OSError:
                continue
            is_dir = os.path.isdir(full) and not os.path.islink(full)
            digest = ""
            if not is_dir and not os.path.islink(full):
                try:
                    if st.st_size <= _HASH_LIMIT:
                        with open(full, "rb") as fh:
                            digest = hashlib.sha1(fh.read()).hexdigest()  # noqa: S324 - change detection
                    else:
                        digest = f"mtime:{st.st_mtime_ns}"
                except OSError:
                    digest = "unreadable"
            out[rel] = (is_dir, 0 if is_dir else st.st_size, digest)
    return out


def diff(before: Snapshot, after: Snapshot) -> list[Change]:
    changes: list[Change] = []
    for rel in sorted(set(before) | set(after)):
        b, a = before.get(rel), after.get(rel)
        if b == a:
            continue
        if b is None and a is not None:
            changes.append(Change(rel, "created", a[0]))
        elif a is None and b is not None:
            changes.append(Change(rel, "deleted", b[0]))
        elif a is not None and b is not None and not (a[0] and b[0]):
            changes.append(Change(rel, "modified", a[0]))
    return changes


def is_benign(change: Change) -> bool:
    return any(fnmatch.fnmatch(change.path, pat) for pat in _BENIGN)


def meaningful(changes: list[Change]) -> list[Change]:
    return [c for c in changes if not is_benign(c)]


def parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""
