import zipfile
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.sources import data_packages
from app.sources.b3_history import FORMAT_VERSION
from app.sources.public_data import closed, export, seed


def cotahist(path, year, built_at):
    table = pa.table({"ticker": ["FICT3"], "trading_date": [date(year, 12, 30)]})
    pq.write_table(table.replace_schema_metadata({"format": FORMAT_VERSION, "built_at": built_at}), path)


def cvm(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(path.stem + ".csv", "a;b\n")


def test_only_closed_years_go_to_the_package_staging_folder(tmp_path):
    cache, source = tmp_path / "cache", tmp_path / "source"
    (cache / "b3_history").mkdir(parents=True)
    (cache / "cvm").mkdir()
    cotahist(cache / "b3_history" / "cotahist_2024.parquet", 2024, "2025-01-05T10:00:00-03:00")
    # Built during its own year: B3 may still have published more sessions.
    cotahist(cache / "b3_history" / "cotahist_2025.parquet", 2025, "2025-12-20T22:00:00-03:00")
    cotahist(cache / "b3_history" / "cotahist_2026.parquet", 2026, "2026-11-18T22:00:00-03:00")
    for name in ("ipe_cia_aberta_2025.zip", "ipe_cia_aberta_2026.zip"):
        cvm(cache / "cvm" / name)
    assert export(cache, source, current_year=2026) == [
        "b3_history/cotahist_2024.parquet",
        "cvm/ipe_cia_aberta_2025.zip",
    ]
    assert export(cache, source, current_year=2026) == []  # Already there, unchanged.
    assert not closed(cache / "b3_history" / "cotahist_2025.parquet", 2026)


def test_the_cache_receives_only_what_it_lacks(tmp_path):
    source, cache = tmp_path / "source", tmp_path / "cache"
    (source / "b3_history").mkdir(parents=True)
    (source / "cvm").mkdir()
    cotahist(source / "b3_history" / "cotahist_2024.parquet", 2024, "2025-01-05T10:00:00-03:00")
    cvm(source / "cvm" / "fca_cia_aberta_2024.zip")
    (cache / "cvm").mkdir(parents=True)
    (cache / "cvm" / "fca_cia_aberta_2024.zip").write_bytes(b"newer copy")
    assert seed(cache, source) == 1
    assert (cache / "b3_history" / "cotahist_2024.parquet").exists()
    assert (cache / "cvm" / "fca_cia_aberta_2024.zip").read_bytes() == b"newer copy"
    assert seed(cache, source) == 0


def fund_quotes(path, period, built_at):
    from app.sources.cvm_funds import QUOTE_SCHEMA

    table = pa.table(
        {"cnpj": [1], "subclass": [None], "date": [date(int(period[:4]), int(period[4:]), 1)], "quota": ["1"]},
        schema=QUOTE_SCHEMA,
    )
    pq.write_table(table.replace_schema_metadata({"format": "1", "period": period, "built_at": built_at}), path)


def test_fund_quotes_are_packaged_once_cvm_stops_rebuilding_the_month(tmp_path):
    cache = tmp_path / "cache"
    (cache / "cvm_funds").mkdir(parents=True)
    # CVM rebuilds the last twelve months: in nov/2026, Oct/2025 is closed.
    fund_quotes(cache / "cvm_funds" / "inf_diario_fi_202510.parquet", "202510", "2026-11-21T10:00:00-03:00")
    # Closed now, but copied while CVM still rebuilt it.
    fund_quotes(cache / "cvm_funds" / "inf_diario_fi_202509.parquet", "202509", "2026-06-01T10:00:00-03:00")
    fund_quotes(cache / "cvm_funds" / "inf_diario_fi_202511.parquet", "202511", "2026-11-21T10:00:00-03:00")
    today = date(2026, 11, 21)
    assert closed(cache / "cvm_funds" / "inf_diario_fi_202510.parquet", 2026, today)
    assert not closed(cache / "cvm_funds" / "inf_diario_fi_202509.parquet", 2026, today)
    assert not closed(cache / "cvm_funds" / "inf_diario_fi_202511.parquet", 2026, today)


def test_packages_install_into_the_backend_public_data_folder():
    from app.sources.public_data import PUBLIC_DATA

    assert data_packages.LOCK.parent / "public_data" == PUBLIC_DATA
    assert PUBLIC_DATA.parent.name == "backend"


def test_install_verifies_all_packages_before_replacing_files(tmp_path, monkeypatch):
    source, output, target = (tmp_path / name for name in ("source", "output", "target"))
    files = {
        "b3_history": "cotahist_2025.parquet",
        "cvm": "ipe_cia_aberta_2025.zip",
        "cvm_funds": "inf_diario_fi_2020.parquet",
        "bcb_ifdata": "ifdata_cadastro_202506.parquet",
        "corporate_debt": "cvm_cri_2025.parquet",
    }
    for folder, filename in files.items():
        (source / folder).mkdir(parents=True)
        (source / folder / filename).write_bytes(b"snapshot")
    data_packages.pack(source, output, "1.0.0")

    def download(url, *, timeout):
        assert "/dados-1.0.0/" in url
        return (output / url.rsplit("/", 1)[1]).open("rb")

    monkeypatch.setattr(data_packages, "urlopen", download)
    lock = output / data_packages.LOCK.name
    data_packages.install(target, lock)
    for folder, filename in files.items():
        assert (target / folder / filename).read_bytes() == b"snapshot"

    existing = target / "b3_history" / files["b3_history"]
    existing.write_bytes(b"previous snapshot")
    (output / "cotinga-corporate_debt.zip").write_bytes(b"incomplete download")
    with pytest.raises(ValueError, match="SHA-256 inválido"):
        data_packages.install(target, lock)
    assert existing.read_bytes() == b"previous snapshot"
