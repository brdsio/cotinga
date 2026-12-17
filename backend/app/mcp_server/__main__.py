"""``python -m app.mcp_server [--email E-MAIL] [--read-only]``: the MCP server over stdio.

The harness starts it and talks over stdin and stdout; the logs go to
stderr. It opens the database the API uses, with the same key and
variables; the investor is the one with ``--email`` (or
``COTINGA_MCP_EMAIL``), or the only one when the database has a single
account. ``--read-only`` leaves out the tools that change the portfolio."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from ..config import Settings, database_path_from_environment, load_environment
from ..database import Database
from .investor import EMAIL_VARIABLE, investor_id
from .server import build_server
from .sources import Sources


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.mcp_server", description="Servidor MCP do Cotinga (stdio).")
    parser.add_argument("--email", help=f"o e-mail da conta no Cotinga (ou {EMAIL_VARIABLE})")
    parser.add_argument("--read-only", action="store_true", help="só consulta: sem as ferramentas que mudam a carteira")
    args = parser.parse_args(argv)
    # stdout is the protocol's: everything else goes to stderr.
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s")

    load_environment()
    path = database_path_from_environment()
    if not path.exists():
        # Settings would create a key for a database that does not exist yet.
        print(f"O banco {path} não existe: inicie o app e crie a sua conta antes de usar o MCP.", file=sys.stderr)
        return 1
    try:
        settings = Settings.from_environment()
        database = Database(settings)
        database.initialize()
        user_id = investor_id(database, args.email or os.getenv(EMAIL_VARIABLE))
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        build_server(database, user_id, Sources.from_settings(settings), read_only=args.read_only).run("stdio")
    finally:
        database.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
