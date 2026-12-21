"""Known-findings file: adopt argprobe on an existing CLI and fail CI only on new defects."""

from __future__ import annotations

import json
from pathlib import Path

from .model import Finding

FORMAT = 1


class BaselineError(ValueError):
    pass


def load(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BaselineError(f"baseline file not found: {path}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BaselineError(f"cannot read baseline {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("known"), list):
        raise BaselineError(f"{path} is not an argprobe baseline (expected {{\"format\": 1, \"known\": [...]}})")
    known = data["known"]
    if not all(isinstance(k, str) for k in known):
        raise BaselineError(f"{path}: every entry in 'known' must be a string")
    return set(known)


def save(path: Path, findings: list[Finding]) -> None:
    data = {"format": FORMAT, "known": sorted({f.fingerprint for f in findings})}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def split(findings: list[Finding], known: set[str]) -> tuple[list[Finding], int]:
    fresh = [f for f in findings if f.fingerprint not in known]
    return fresh, len(findings) - len(fresh)
