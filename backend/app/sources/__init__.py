"""Clients of the public data sources: B3, CVM, Fundos.NET, Tesouro Transparente,
Banco Central, ANBIMA/SND, Yahoo and the data packages installed in ``backend/public_data``;
and GitHub's releases of Cotinga itself (``github_releases``), for the notice
of a new version.

Each module speaks to one source and knows nothing of the investor's ledger
nor of the rest of the app, only the foundation (``models``, ``background``).
``official_items`` and ``b3_names`` are what several readers share: an official
distribution before it is stored, and how B3 names a security in words."""
