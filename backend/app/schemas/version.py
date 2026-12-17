"""The running version and the newer release the menu offers."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel


class UpdateResponse(BaseModel):
    """A release newer than the one running."""

    version: str
    url: str
    published_on: date


class VersionResponse(BaseModel):
    version: str
    # Running in the Docker image: the update is `git pull` and `docker compose up --build`.
    docker: bool
    # None when the running version is the latest, or nothing is known.
    update: UpdateResponse | None
