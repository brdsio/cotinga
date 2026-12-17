from __future__ import annotations

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, select

from app.core.catalog import normalize_name
from app.database import Database
from app.main import create_app
from app.models import Institution, InvestmentAccount
from app.schemas.common import clean_tax_id
from tests.conftest import ORIGIN, register


def test_initial_catalog_and_registration_are_not_reapplied_on_startup(settings):
    app = create_app(settings)
    with TestClient(app, base_url=ORIGIN) as client:
        with Session(app.state.database.engine) as db:
            institutions = db.exec(select(Institution).order_by(Institution.id)).all()
            assert len(institutions) == 33
            tax_ids = [i.tax_id for i in institutions if i.tax_id]
            assert len(set(tax_ids)) == len(tax_ids) and all(clean_tax_id(item) == item for item in tax_ids)
            assert all(i.normalized_name == normalize_name(i.name) for i in institutions)
            initial = [i for i in institutions if i.id in ("agora", "btg-pactual", "xp")]
            assert [(i.id, i.name, i.search_aliases, i.default_currency, i.tax_id) for i in initial] == [
                ("agora", "Ágora", "", "BRL", "74014747000135"),
                ("btg-pactual", "BTG Pactual", "BTG", "BRL", "43815158000122"),
                ("xp", "XP", "", "BRL", "02332886000104"),
            ]
            assert db.exec(select(InvestmentAccount)).all() == []

        user_id = register(client).json()["user"]["id"]
        with Session(app.state.database.engine) as db:
            accounts = db.exec(select(InvestmentAccount)).all()
            catalog = db.exec(select(Institution.id)).all()
            assert sorted((a.user_id, a.institution_id) for a in accounts) == sorted((user_id, i) for i in catalog)
            btg = db.get(Institution, "btg-pactual")
            btg.name = "Nome preservado"
            db.add(btg)
            for account in accounts:
                if account.institution_id != "btg-pactual":
                    db.delete(account)
                else:
                    account_id = account.id
            db.commit()

    database = Database(settings)
    try:
        database.initialize()
        with Session(database.engine) as db:
            assert db.get(Institution, "btg-pactual").name == "Nome preservado"
            assert [a.id for a in db.exec(select(InvestmentAccount)).all()] == [account_id]
    finally:
        database.dispose()


def test_migrations_create_exactly_the_models(settings):
    """A model changed without a new revision fails here (as `alembic check`)."""
    database = Database(settings)
    try:
        database.initialize()
        with database.engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, SQLModel.metadata) == []
    finally:
        database.dispose()
