"""Market data kept in the database: the catalog of B3 codes, daily prices
and quotes, quantity events, official distributions and their worker, the
benchmarks, the exchange calendar and the queue every price update goes
through (``refresh_queue``).

``data`` is the synchronization pipeline of listed instruments; the rest
feeds or reads it. Market data imports no asset class: what an investor's
ledger does after a sync is handed in by the runtime
(``data.configure_credit_reviewer``)."""
