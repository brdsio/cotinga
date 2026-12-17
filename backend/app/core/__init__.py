"""What every asset class shares, below them all: users and sessions
(``auth``), portfolios, platforms and accounts (``portfolio``, with the
platforms' catalog in ``catalog``), the skeleton each class's movements follow
(``asset_movements.AssetClass``) and the errors they raise (``errors``), the
income tax and IOF tables (``taxation``), the time-weighted return
(``time_weighted``) and the precision ledgers compute in (``decimals``).

Core imports no asset class: what puts them together is in
``investments``. The tables stay in ``app/models.py``: one module, one
metadata for Alembic."""
