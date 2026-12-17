"""The latest Cotinga release published on GitHub, for the "new version"
notice in the menu.

``GET /repos/{repo}/releases/latest`` answers the newest release that is
neither a draft nor a pre-release: its tag (``v0.2.0``), its page and when it
was published. Without a token GitHub allows 60 requests an hour per address;
the backend asks every six hours (``jobs.check_updates``), never the browser.
A private repository, or one without releases, answers 404, and
then there is simply no notice.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)

REPOSITORY = "brdsio/cotinga"
URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True, slots=True)
class Release:
    tag: str
    url: str
    published_on: date


def parse_release(payload: object) -> Release | None:
    """The release in GitHub's answer; None when a field is missing."""
    if not isinstance(payload, dict):
        return None
    tag, url, published = payload.get("tag_name"), payload.get("html_url"), payload.get("published_at")
    if not (isinstance(tag, str) and isinstance(url, str) and isinstance(published, str)):
        return None
    try:
        instant = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return None
    if instant.tzinfo is None:
        return None
    return Release(tag=tag, url=url, published_on=instant.astimezone(SAO_PAULO).date())


def fetch_latest() -> Release | None:
    """The latest release, or None when there is none to see (404)."""
    response = httpx.get(
        URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Cotinga"},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return parse_release(response.json())


class LatestRelease:
    """The last answer GitHub gave, kept in memory: the menu reads it with
    no network call. A failed check keeps the previous answer."""

    def __init__(self, fetch: Callable[[], Release | None] = fetch_latest) -> None:
        self._fetch = fetch
        self._lock = threading.Lock()
        self._release: Release | None = None

    @property
    def release(self) -> Release | None:
        with self._lock:
            return self._release

    def refresh(self) -> None:
        try:
            release = self._fetch()
        except (httpx.HTTPError, ValueError):
            logger.warning("Não foi possível consultar a última versão do Cotinga no GitHub", exc_info=True)
            return
        with self._lock:
            self._release = release
