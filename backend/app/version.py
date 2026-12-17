"""The running Cotinga's version, and how two versions compare.

``backend/pyproject.toml`` is the one place the version is written: it ships
with the code (the Docker image copies it), so it never lags behind it. A
release tag (``v0.2.0``) says the same version, which the release workflow
checks against this file and ``frontend/package.json``.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

_PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def _read() -> str:
    try:
        return tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "0.0.0"


VERSION = _read()


def parse(version: str) -> tuple[int, int, int] | None:
    """``0.2.0`` or ``v0.2.0`` as numbers; None for anything else, such as
    a pre-release (``v0.2.0-rc.1``), which is never offered as an update."""
    match = _SEMVER.fullmatch(version.strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def is_newer(candidate: str, current: str = VERSION) -> bool:
    new, old = parse(candidate), parse(current)
    return new is not None and old is not None and new > old
