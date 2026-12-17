from sqlmodel import Session, select

from app.models import Institution, Portfolio, User, UserSession
from app.security import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from tests.conftest import ORIGIN, register


def headers(client, base):
    return {**base, "X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME)}


def test_register_creates_exactly_one_principal_atomically(client, app, monkeypatch):
    response = register(client, email="  ANA@Example.COM ")
    assert response.status_code == 201
    assert response.json()["portfolio"]["name"] == "Pessoal"
    assert response.json()["user"]["email"] == "ana@example.com"
    assert client.cookies.get(SESSION_COOKIE_NAME) and client.cookies.get(CSRF_COOKIE_NAME)
    assert [x["name"] for x in client.get("/api/portfolio").json()["portfolios"]] == ["Pessoal"]
    overview = client.get("/api/portfolio").json()
    platforms = [x["institution"]["id"] for x in overview["accounts"]]
    assert platforms == [x["id"] for x in overview["institutions"]]
    assert len(platforms) == 33 and platforms[:3] == ["btg-pactual", "xp", "agora"]
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(Portfolio)).all()) == 1
        # Creates accounts, not institutions: these are the catalog's.
        assert all(item.owner_user_id is None for item in db.exec(select(Institution)).all())


def test_duplicate_email_creates_no_extra_portfolio(client, app):
    assert register(client).status_code == 201
    assert register(client, email="ANA@EXAMPLE.COM").status_code == 409
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(User)).all()) == len(db.exec(select(Portfolio)).all()) == 1


def test_portfolios_are_free_names_unique_per_user_and_rename_keeps_id(client, post_headers):
    principal = register(client).json()["portfolio"]
    updated = client.patch(
        f"/api/portfolios/{principal['id']}", headers=headers(client, post_headers), json={"name": "Ações"}
    )
    assert updated.status_code == 200 and updated.json()["id"] == principal["id"]
    for name in ["Fundos", "Títulos públicos"]:
        assert (
            client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": name}).status_code
            == 201
        )
    assert (
        client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": " ações "}).status_code
        == 409
    )
    assert [x["name"] for x in client.get("/api/portfolio").json()["portfolios"]] == [
        "Ações",
        "Fundos",
        "Títulos públicos",
    ]


def test_private_resources_cannot_be_used_by_another_user(settings, post_headers):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings)
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        first_portfolio = register(first, email="a@example.com").json()["portfolio"]
        second_portfolio = register(second, email="b@example.com").json()["portfolio"]
        custom = first.post(
            "/api/accounts",
            headers=headers(first, post_headers),
            json={"institution_name": "Raiz", "default_currency": "BRL", "nickname": "Conta"},
        )
        assert custom.status_code == 201
        custom_id = custom.json()["institution"]["id"]
        assert (
            second.patch(
                f"/api/portfolios/{first_portfolio['id']}",
                headers=headers(second, post_headers),
                json={"name": "Invadido"},
            ).status_code
            == 404
        )
        assert (
            second.post(
                "/api/accounts",
                headers=headers(second, post_headers),
                json={"institution_id": custom_id, "default_currency": "BRL"},
            ).status_code
            == 404
        )
        assert all(x["name"] != "Raiz" for x in second.get("/api/portfolio").json()["institutions"])
        assert second_portfolio["id"] != first_portfolio["id"]


def test_account_ids_are_private(settings, post_headers):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings)
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        register(first, email="a@example.com")
        register(second, email="b@example.com")
        account = first.post(
            "/api/accounts",
            headers=headers(first, post_headers),
            json={"institution_id": "btg-pactual", "default_currency": "BRL"},
        ).json()
        others = second.get("/api/portfolio").json()["accounts"]
        assert len(others) == 33 and account["id"] not in {item["id"] for item in others}
        assert (
            second.patch(
                f"/api/accounts/{account['id']}", headers=headers(second, post_headers), json={"nickname": "Invasão"}
            ).status_code
            == 404
        )


def test_logout_revokes_session(client, app, post_headers):
    register(client)
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert client.post("/api/auth/logout", headers=headers(client, post_headers), json={}).status_code == 200
    client.cookies.set(SESSION_COOKIE_NAME, token)
    assert client.get("/api/auth/me").status_code == 401
    with Session(app.state.database.engine) as db:
        assert db.exec(select(UserSession)).one().revoked_at is not None


def test_user_can_update_profile_and_password(client, post_headers):
    register(client)
    request_headers = headers(client, post_headers)

    profile = client.patch(
        "/api/auth/me",
        headers=request_headers,
        json={"name": "Ana Souza", "email": "NOVA@example.com"},
    )
    assert profile.status_code == 200
    assert profile.json()["name"] == "Ana Souza"
    assert profile.json()["email"] == "nova@example.com"

    wrong = client.patch(
        "/api/auth/password",
        headers=request_headers,
        json={"current_password": "incorreta", "new_password": "outra-senha-segura"},
    )
    assert wrong.status_code == 400
    changed = client.patch(
        "/api/auth/password",
        headers=request_headers,
        json={"current_password": "senha-segura", "new_password": "outra-senha-segura"},
    )
    assert changed.status_code == 200
    assert (
        client.post(
            "/api/auth/login",
            headers=post_headers,
            json={"email": "nova@example.com", "password": "outra-senha-segura"},
        ).status_code
        == 200
    )


def test_state_changes_require_origin_and_json(client):
    payload = {"name": "Ana Lima", "email": "ana@example.com", "password": "senha-segura"}
    assert client.post("/api/auth/register", json=payload).status_code == 403
    assert (
        client.post(
            "/api/auth/register", headers={"Origin": ORIGIN, "Content-Type": "text/plain"}, content="{}"
        ).status_code
        == 415
    )


def test_registration_closes_after_the_first_account(settings):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(replace(settings, open_registration=False)), base_url=ORIGIN) as client:
        assert register(client).status_code == 201
        assert register(client, email="outra@example.com").status_code == 403


def test_login_is_blocked_after_repeated_failures(client, post_headers):
    register(client)

    def attempt(password):
        return client.post(
            "/api/auth/login", headers=post_headers, json={"email": "ana@example.com", "password": password}
        )

    assert [attempt("errada").status_code for _ in range(10)] == [401] * 10
    assert attempt("senha-segura").status_code == 429


def test_changing_the_password_signs_out_other_sessions(client, app, post_headers):
    register(client)
    stolen = client.cookies.get(SESSION_COOKIE_NAME)
    assert (
        client.post(
            "/api/auth/login", headers=post_headers, json={"email": "ana@example.com", "password": "senha-segura"}
        ).status_code
        == 200
    )
    assert (
        client.patch(
            "/api/auth/password",
            headers=headers(client, post_headers),
            json={"current_password": "senha-segura", "new_password": "outra-senha-segura"},
        ).status_code
        == 200
    )
    assert client.get("/api/auth/me").status_code == 200
    # The stolen cookie replaces the current one, on the domain the server set it for.
    domain = next(cookie.domain for cookie in client.cookies.jar if cookie.name == SESSION_COOKIE_NAME)
    client.cookies.set(SESSION_COOKIE_NAME, stolen, domain=domain)
    assert client.get("/api/auth/me").status_code == 401


def test_oversized_bodies_are_rejected_before_parsing(client, post_headers):
    body = b'{"email": "ana@example.com", "password": "' + b"x" * 300_000 + b'"}'
    assert client.post("/api/auth/login", headers=post_headers, content=body).status_code == 413
    # Chunked: no Content-Length to check, so the bytes are counted as they arrive.
    chunks = (body[i : i + 50_000] for i in range(0, len(body), 50_000))
    assert client.post("/api/auth/login", headers=post_headers, content=chunks).status_code == 413


def test_api_documentation_is_not_served_and_responses_carry_security_headers(client):
    assert [client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")] == [404] * 3
    response = client.get("/api/auth/me")
    assert response.headers["x-content-type-options"] == "nosniff" and response.headers["x-frame-options"] == "DENY"
