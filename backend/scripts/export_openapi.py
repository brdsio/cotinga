"""Writes the API's OpenAPI document, for the frontend's generated types.

Builds the app with throwaway settings (no database file is created: the
schema comes from the routes alone) and prints the JSON, or writes it to the
path given as the first argument.

    uv run python scripts/export_openapi.py [openapi.json]
"""

from __future__ import annotations

import json
import secrets
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _references(node: object, found: set[str]) -> set[str]:
    """Every schema name reachable from ``node`` through ``$ref``."""
    if isinstance(node, dict):
        reference = node.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/components/schemas/"):
            found.add(reference.rsplit("/", 1)[1])
        for value in node.values():
            _references(value, found)
    elif isinstance(node, list):
        for value in node:
            _references(value, found)
    return found


def require_response_fields(document: dict) -> None:
    """Marks every field of a response-only schema as required.

    FastAPI serializes a response model with all its fields, defaults
    included, but pydantic's schema lists a field with a default as optional.
    Request schemas keep their optional fields: the client may omit them.
    """
    schemas = document["components"]["schemas"]
    inputs: set[str] = set()
    for path in document["paths"].values():
        for operation in path.values():
            _references(operation.get("requestBody"), inputs)
    pending = set(inputs)
    while pending:  # What a request schema points to is a request schema too.
        name = pending.pop()
        for referenced in _references(schemas.get(name), set()):
            if referenced not in inputs:
                inputs.add(referenced)
                pending.add(referenced)
    for name, schema in schemas.items():
        if schema.get("x-sparse"):
            continue  # Serialized with the fields set only: optional for real.
        if name not in inputs and schema.get("type") == "object" and "properties" in schema:
            schema["required"] = sorted(schema["properties"])


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings = Settings(
            database_path=Path(directory) / "openapi.db",
            database_key=secrets.token_hex(32),
            allowed_origins=("http://testserver",),
            cookie_secure=False,
        )
        document = create_app(settings).openapi()
    require_response_fields(document)
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
