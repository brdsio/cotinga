"""Public market data installed from packages (``backend/public_data``).

B3's closed COTAHIST years (``b3_history``), CVM's open data files (``cvm``)
of closed years, the daily quotas of funds of the months CVM no longer
rebuilds (``cvm_funds``), the quarters of Banco Central's IF.data registry
of institutions (``bcb_ifdata``) and corporate debt's files (``corporate_debt``:
the SND's registry, ANBIMA's indicative prices kept so far and CVM's CRI and
CRA reports of closed years): a new installation starts with them instead of
downloading everything. On start, the files the local cache lacks are copied
into it; from there the cache refreshes them as before, and the current year
is always downloaded.

To update the local package staging folder from the local cache (``data`` by default,
the folder of ``COTINGA_DATABASE_PATH``)::

    uv run python -m app.sources.public_data export [cache folder]
"""

from __future__ import annotations

import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

PUBLIC_DATA = Path(__file__).resolve().parents[2] / "public_data"
FOLDERS = {
    "b3_history": "cotahist_*.parquet",
    "cvm": "*.zip",
    "cvm_funds": "inf_diario_fi_*.parquet",
    "bcb_ifdata": "ifdata_cadastro_*.parquet",
    "corporate_debt": "*.parquet",
}


def seed(cache: Path, source: Path = PUBLIC_DATA) -> int:
    """Copy into the cache the files it does not have; the number copied."""
    copied = 0
    for folder, pattern in FOLDERS.items():
        for file in sorted((source / folder).glob(pattern)):
            target = cache / folder / file.name
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".part")
            shutil.copy2(file, temporary)
            temporary.replace(target)
            copied += 1
    return copied


def _year(file: Path) -> int | None:
    match = re.search(r"_(\d{4})\.\w+$", file.name)
    return int(match[1]) if match else None


def closed(file: Path, current_year: int, today: date | None = None) -> bool:
    """A year that will not change: COTAHIST built after the year ended;
    CVM files of years before the current one; fund quotas of a month CVM
    no longer rebuilds, copied after that."""
    if file.parent.name == "corporate_debt":
        # ANBIMA's indicative prices are published for a few days only: the
        # history kept is the only copy, exported as it grows. The SND's
        # registry goes as a starting point; CVM's CRI and CRA, by closed year.
        if file.name.startswith(("anbima_debentures_", "snd_registry")):
            return True
        year = _year(file)
        return year is not None and year < current_year
    if file.name.startswith("ifdata_cadastro_"):
        import pyarrow.parquet as pq

        from .bank_issuers import FORMAT_VERSION as ISSUERS_FORMAT
        from .bank_issuers import closed as closed_quarter

        metadata = {key.decode(): value.decode() for key, value in (pq.read_schema(file).metadata or {}).items()}
        period = metadata.get("period", "")
        return (
            metadata.get("format") == ISSUERS_FORMAT
            and bool(metadata.get("built_at"))
            and period.isdigit()
            and closed_quarter(period, datetime.fromisoformat(metadata["built_at"]))
        )
    if file.name.startswith("inf_diario_fi_"):
        import pyarrow.parquet as pq

        from .cvm_funds import FORMAT_VERSION as FUNDS_FORMAT
        from .cvm_funds import closed_period

        metadata = {key.decode(): value.decode() for key, value in (pq.read_schema(file).metadata or {}).items()}
        period = metadata.get("period", "")
        today = today or date.today()
        return (
            metadata.get("format") == FUNDS_FORMAT
            and bool(metadata.get("built_at"))
            and period.isdigit()
            and closed_period(period, today)
            and closed_period(period, datetime.fromisoformat(metadata["built_at"]).date())
        )
    year = _year(file)
    if year is None or year >= current_year:
        return False
    if file.suffix == ".parquet":
        import pyarrow.parquet as pq

        from .b3_history import FORMAT_VERSION

        metadata = {key.decode(): value.decode() for key, value in (pq.read_schema(file).metadata or {}).items()}
        return (
            metadata.get("format") == FORMAT_VERSION
            and bool(metadata.get("built_at"))
            and datetime.fromisoformat(metadata["built_at"]).year > year
        )
    return True


def export(cache: Path, target: Path = PUBLIC_DATA, current_year: int | None = None) -> list[str]:
    """Copy the cache's closed years into the local package staging folder."""
    current_year = current_year or datetime.now().year
    exported = []
    for folder, pattern in FOLDERS.items():
        for file in sorted((cache / folder).glob(pattern)):
            destination = target / folder / file.name
            if not closed(file, current_year):
                continue
            if destination.exists() and destination.read_bytes() == file.read_bytes():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, destination)
            exported.append(f"{folder}/{file.name}")
    return exported


if __name__ == "__main__":
    if sys.argv[1:2] != ["export"] or len(sys.argv) > 3:
        sys.exit("Uso: python -m app.sources.public_data export [pasta do cache]")
    for name in export(Path(sys.argv[2] if len(sys.argv) == 3 else "data")):
        print(name)
