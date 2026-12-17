"""Amplia o catálogo de instituições com bancos e corretoras de varejo.

Revision ID: 0011_more_institutions
Revises: 0010_b3_listed_funds
Create Date: 2026-12-15 13:00:00.000000
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "0011_more_institutions"
down_revision: str | Sequence[str] | None = "0010_b3_listed_funds"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# id, name, normalized name, aliases, CNPJ. The CNPJ is the headquarters' in
# the Central Bank's registry (IF.data, 2026-09): the broker's, printed on its
# notes, or the bank's when it has none. Clear and Rico are brands of XP, whose
# CNPJ is XP's; Safra's broker could not be told from its asset manager.
CATALOG = (
    ("ativa", "Ativa Investimentos", "ativa investimentos", "Ativa", "33775974000104"),
    ("banco-do-brasil", "Banco do Brasil", "banco do brasil", "BB", "00000000000191"),
    ("banrisul", "Banrisul", "banrisul", "", "93026847000126"),
    ("bmg", "Banco BMG", "banco bmg", "BMG", "61186680000174"),
    ("bradesco", "Bradesco", "bradesco", "", "61855045000132"),
    ("c6", "C6 Bank", "c6 bank", "C6|Banco C6", "32345784000186"),
    ("caixa", "Caixa", "caixa", "Caixa Econômica Federal", "00360305000104"),
    ("clear", "Clear", "clear", "Clear Corretora", None),
    ("daycoval", "Daycoval", "daycoval", "Banco Daycoval", "49241570000162"),
    ("eqi", "EQI Investimentos", "eqi investimentos", "EQI", "47965438000178"),
    ("genial", "Genial Investimentos", "genial investimentos", "Genial", "27652684000162"),
    ("inter", "Inter", "inter", "Banco Inter|Inter Invest", "18945670000146"),
    ("itau", "Itaú", "itau", "Itaú Corretora|Itaú Unibanco|Íon", "61194353000164"),
    ("mercado-pago", "Mercado Pago", "mercado pago", "", "87963450000168"),
    ("mirae", "Mirae Asset", "mirae asset", "Mirae", "12392983000138"),
    ("monte-bravo", "Monte Bravo", "monte bravo", "", "50489148000100"),
    ("nova-futura", "Nova Futura", "nova futura", "", "04257795000179"),
    ("nubank", "Nubank", "nubank", "Nu Invest|NuInvest|Nu Investimentos|Easynvest", "62169875000179"),
    ("pagbank", "PagBank", "pagbank", "PagSeguro|PagInvest", "46403683000129"),
    ("picpay", "PicPay", "picpay", "", "07138049000154"),
    ("planner", "Planner", "planner", "", "00806535000154"),
    ("rb", "RB Investimentos", "rb investimentos", "", "89960090000176"),
    ("rico", "Rico", "rico", "", None),
    ("safra", "Safra", "safra", "Banco Safra", None),
    ("santander", "Santander", "santander", "Toro|Toro Investimentos", "29162769000198"),
    ("sicoob", "Sicoob", "sicoob", "", "07397614000106"),
    ("sicredi", "Sicredi", "sicredi", "", "01181521000155"),
    ("sofisa", "Sofisa Direto", "sofisa direto", "Sofisa|Banco Sofisa", "60889128000180"),
    ("terra", "Terra Investimentos", "terra investimentos", "", "03751794000113"),
    ("warren", "Warren", "warren", "", "92875780000131"),
)


def upgrade() -> None:
    now = datetime.now(UTC)
    op.bulk_insert(
        sa.table(
            "institutions",
            sa.column("id", sa.String),
            sa.column("name", sa.String),
            sa.column("normalized_name", sa.String),
            sa.column("search_aliases", sa.String),
            sa.column("default_currency", sa.String),
            sa.column("tax_id", sa.String),
            sa.column("created_at", sa.DateTime(timezone=True)),
        ),
        [
            {
                "id": identifier,
                "name": name,
                "normalized_name": normalized,
                "search_aliases": aliases,
                "default_currency": "BRL",
                "tax_id": tax_id,
                "created_at": now,
            }
            for identifier, name, normalized, aliases, tax_id in CATALOG
        ],
    )


def downgrade() -> None:
    institutions = sa.table("institutions", sa.column("id", sa.String))
    op.execute(institutions.delete().where(institutions.c.id.in_([item[0] for item in CATALOG])))
