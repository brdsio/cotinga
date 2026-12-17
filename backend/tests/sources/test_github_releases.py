from datetime import date

import httpx

from app.sources.github_releases import LatestRelease, Release, parse_release

PAYLOAD = {
    "tag_name": "v0.2.0",
    "html_url": "https://github.com/brdsio/cotinga/releases/tag/v0.2.0",
    # 01:30 in UTC is still the day before in São Paulo.
    "published_at": "2026-12-20T01:30:00Z",
}


def test_a_release_is_dated_on_the_sao_paulo_day_it_was_published():
    release = parse_release(PAYLOAD)
    assert release == Release(tag="v0.2.0", url=PAYLOAD["html_url"], published_on=date(2026, 12, 19))


def test_an_answer_missing_a_field_is_no_release():
    assert parse_release({**PAYLOAD, "tag_name": None}) is None
    assert parse_release({**PAYLOAD, "published_at": "ontem"}) is None
    assert parse_release([]) is None


def test_a_failed_check_keeps_the_last_known_release():
    answers = [Release("v0.2.0", "https://example.com", date(2026, 12, 19)), httpx.ConnectError("sem rede")]

    def fetch():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    latest = LatestRelease(fetch)
    assert latest.release is None
    latest.refresh()
    latest.refresh()
    assert latest.release is not None and latest.release.tag == "v0.2.0"
