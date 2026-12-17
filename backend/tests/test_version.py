from datetime import date

from app.sources.github_releases import LatestRelease, Release
from app.version import VERSION, is_newer, parse

from .conftest import register


def test_only_a_higher_final_release_is_newer():
    assert parse("v1.10.0") == (1, 10, 0)
    assert is_newer("v1.10.0", "1.9.3")
    assert not is_newer("v1.9.3", "1.9.3")
    assert not is_newer("v1.9.0", "1.9.3")
    # A pre-release or an odd tag is never offered.
    assert not is_newer("v2.0.0-rc.1", "1.9.3")
    assert not is_newer("latest", "1.9.3")


def test_the_version_comes_from_pyproject():
    assert parse(VERSION) is not None


def published(tag: str) -> LatestRelease:
    latest = LatestRelease(
        lambda: Release(tag, f"https://github.com/brdsio/cotinga/releases/tag/{tag}", date(2026, 12, 19))
    )
    latest.refresh()
    return latest


def test_the_menu_is_offered_a_newer_release(client, app):
    register(client)
    major, minor, patch = parse(VERSION)
    app.state.runtime.latest_release = published(f"v{major}.{minor + 1}.0")

    body = client.get("/api/version").json()

    assert body["version"] == VERSION
    assert body["docker"] is False
    assert body["update"] == {
        "version": f"{major}.{minor + 1}.0",
        "url": f"https://github.com/brdsio/cotinga/releases/tag/v{major}.{minor + 1}.0",
        "published_on": "2026-12-19",
    }


def test_no_update_when_the_running_version_is_the_latest_or_the_check_is_off(client, app):
    register(client)
    assert client.get("/api/version").json()["update"] is None  # Off in the tests' settings.

    app.state.runtime.latest_release = published(f"v{VERSION}")
    assert client.get("/api/version").json()["update"] is None


def test_the_version_needs_a_session(client):
    assert client.get("/api/version").status_code == 401
