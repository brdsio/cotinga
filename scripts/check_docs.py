"""Confere que a documentação aponta para o que existe.

- Todo link relativo de um .md leva a um arquivo que existe e, com âncora,
  a um título que existe nele.
- Todo caminho de código citado entre crases (`listed/ledger.py`,
  `frontend/lib/asset-routes.ts`) existe no repositório.
- Toda rota de `frontend/app` (uma pasta com `page.tsx`) é citada entre
  crases em alguma página de docs/telas ou docs/classes, com qualquer nome
  no segmento dinâmico (`/investments/[id]`).

Uso: python scripts/check_docs.py
"""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"node_modules", ".git", ".next", ".venv", "data"}

# Onde um caminho citado sem a raiz costuma morar.
BASES = (
    "",
    "backend",
    "backend/app",
    "frontend",
    "frontend/components",
    "frontend/lib",
    "docs",
)

# Arquivos que existem fora do repositório, citados como referência: o cache
# local do backend, programas e projetos de terceiros.
EXTERNAL = (
    re.compile(r"^(backend/)?data/"),  # fora do git: só existe onde o app rodou
    re.compile(r"^(IRPF\d+/)?lib/resources/"),  # o programa do IRPF
    re.compile(r"^openapi\.json$"),  # gerado e apagado por `npm run api:types`
    re.compile(r"^exchange_calendar_bvmf\.py$"),  # quantopian/trading_calendars
    re.compile(r"^node_modules/"),
)

CODE_SPAN = re.compile(r"`([^`\s]+)`")
LINK = re.compile(r"\]\(([^)\s]+)\)")
PATH_LIKE = re.compile(r"^[\w.\[\]()-]+(/[\w.\[\]()-]*)*$")
EXTENSIONS = (".py", ".ts", ".tsx", ".mjs", ".md", ".json", ".toml", ".yml", ".yaml", ".css", ".ps1", ".sh")


def markdown_files() -> list[Path]:
    return sorted(path for path in ROOT.rglob("*.md") if not SKIP_DIRS.intersection(path.relative_to(ROOT).parts))


def anchor(title: str) -> str:
    """O id que o GitHub dá a um título."""
    title = unicodedata.normalize("NFC", title.strip().lower())
    title = re.sub(r"[^\w\- ]", "", title)
    return title.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    found: set[str] = set()
    in_code = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and line.startswith("#"):
            found.add(anchor(line.lstrip("#")))
    return found


def without_code_blocks(text: str) -> str:
    return re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)


def looks_like_path(token: str) -> bool:
    if not PATH_LIKE.match(token) or token.startswith(("http", "/", ".")):
        return False
    if any(pattern.search(token) for pattern in EXTERNAL):
        return False
    return token.endswith(EXTENSIONS) or (token.endswith("/") and "/" in token[:-1])


def path_exists(token: str, document: Path) -> bool:
    if "/" not in token:
        # Um nome solto ("ledger.py") vale se existir em algum lugar.
        return any(not SKIP_DIRS.intersection(found.relative_to(ROOT).parts) for found in ROOT.rglob(token))
    candidates = [document.parent / token] + [ROOT / base / token for base in BASES]
    return any(candidate.exists() for candidate in candidates)


def check(document: Path) -> list[str]:
    problems: list[str] = []
    relative = document.relative_to(ROOT)
    text = without_code_blocks(document.read_text(encoding="utf-8"))
    for target in LINK.findall(text):
        if re.match(r"^[a-z]+:", target):
            continue
        path, _, fragment = target.partition("#")
        resolved = (document.parent / path).resolve() if path else document
        if not resolved.exists():
            problems.append(f"{relative}: link quebrado: {target}")
        elif fragment and resolved.suffix == ".md" and fragment not in anchors(resolved):
            problems.append(f"{relative}: âncora inexistente: {target}")
    for token in CODE_SPAN.findall(text):
        if looks_like_path(token) and not path_exists(token, document):
            problems.append(f"{relative}: caminho inexistente: {token}")
    return problems


def routes() -> list[str]:
    """As rotas do App Router, sem os grupos entre parênteses."""
    app = ROOT / "frontend" / "app"
    found = []
    for page in sorted(app.rglob("page.tsx")):
        parts = [part for part in page.parent.relative_to(app).parts if not part.startswith("(")]
        found.append("/" + "/".join(parts))
    return found


def route_key(route: str) -> str:
    return re.sub(r"\[[^\]]*\]", "[]", route.rstrip("/") or "/")


def undocumented_routes() -> list[str]:
    cited: set[str] = set()
    for document in [page for folder in ("telas", "classes") for page in sorted((ROOT / "docs" / folder).glob("*.md"))]:
        text = without_code_blocks(document.read_text(encoding="utf-8"))
        cited.update(route_key(token) for token in CODE_SPAN.findall(text) if token.startswith("/"))
    return [
        f"frontend/app: a rota {route} não é citada em docs/telas nem docs/classes"
        for route in routes()
        if route_key(route) not in cited
    ]


def main() -> int:
    problems = [problem for document in markdown_files() for problem in check(document)]
    problems += undocumented_routes()
    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} problema(s) na documentação.")
        return 1
    print(f"Documentação conferida: {len(markdown_files())} arquivos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
