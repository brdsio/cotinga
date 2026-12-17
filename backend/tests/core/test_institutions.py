"""The catalog of institutions and the ones the investor creates."""

from __future__ import annotations

from sqlmodel import Session

from app.models import Institution, User
from tests.conftest import register
from tests.core.test_auth import headers


def test_a_platform_by_name_or_alias_is_the_catalogs(client, post_headers):
    register(client)
    for name in ("nubank", "NuInvest", "Easynvest"):
        account = client.post(
            "/api/accounts",
            headers=headers(client, post_headers),
            json={"institution_name": name, "default_currency": "BRL"},
        ).json()
        assert (account["institution"]["id"], account["institution"]["tax_id"]) == ("nubank", "62169875000179")


def test_a_platform_created_before_the_catalog_had_it_stays_the_investors(client, app, post_headers):
    register(client)
    with Session(app.state.database.engine) as db:
        user = db.get(User, 1)
        # As it was recorded while the catalog had neither.
        for identifier, name, tax_id in (
            ("custom-a", "Daycoval", None),
            ("custom-b", "Minha corretora", "92875780000131"),
        ):
            db.add(
                Institution(
                    id=identifier,
                    owner_user_id=user.id,
                    name=name,
                    normalized_name=name.casefold(),
                    default_currency="BRL",
                    tax_id=tax_id,
                )
            )
        db.commit()
    shown = {item["id"] for item in client.get("/api/portfolio").json()["institutions"]}
    assert {"custom-a", "custom-b", "itau"} <= shown and not {"daycoval", "warren"} & shown
    account = client.post(
        "/api/accounts",
        headers=headers(client, post_headers),
        json={"institution_name": "Daycoval", "default_currency": "BRL"},
    ).json()
    assert account["institution"]["id"] == "custom-a"
