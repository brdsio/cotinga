"""Listed securities (B3): the ledger that replays trades in trading-date
units, the analytics that turn it and the market data into the screens'
series, the positions (``positions``) and the services behind the routes.

Its sync is ``market.data.synchronize_instrument``: B3's prices, events and
official documents are the same machinery for every listed instrument."""
