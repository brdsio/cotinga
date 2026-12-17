"""The running version, and the newer release when GitHub has one."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import AppRuntime, AppSettings, Authenticated
from ..schemas import UpdateResponse, VersionResponse
from ..version import VERSION, is_newer, parse

router = APIRouter(tags=["version"])


@router.get("/api/version", response_model=VersionResponse)
def version(runtime: AppRuntime, settings: AppSettings, auth: Authenticated):
    """No network here: the answer GitHub gave the last check (jobs.check_updates)."""
    release = runtime.latest_release.release if runtime.latest_release is not None else None
    update = None
    if release is not None and is_newer(release.tag):
        number = ".".join(str(part) for part in parse(release.tag) or ())
        update = UpdateResponse(version=number, url=release.url, published_on=release.published_on)
    return VersionResponse(version=VERSION, docker=settings.docker, update=update)
