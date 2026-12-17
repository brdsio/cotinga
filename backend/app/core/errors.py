"""The error every domain raises when what was asked for is not the investor's."""

from __future__ import annotations


class ResourceNotFoundError(Exception):
    pass
