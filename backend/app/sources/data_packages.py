"""Build and install versioned snapshots of public market data."""

import argparse
import hashlib
import json
import shutil
from fnmatch import fnmatchcase
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_STORED, ZipFile

from .public_data import FOLDERS, PUBLIC_DATA

RELEASES = "https://github.com/brdsio/cotinga/releases/download"
LOCK = PUBLIC_DATA.with_name("public-data.lock.json")
ODBL = "Open Database License 1.0: https://opendatacommons.org/licenses/odbl/1-0/"
CVM = f"Fonte: Comissão de Valores Mobiliários (CVM), https://dados.cvm.gov.br/\n{ODBL}"
NOTICES = {
    "b3_history": "Fonte: B3, séries históricas COTAHIST, https://www.b3.com.br/",
    "cvm": CVM,
    "cvm_funds": CVM,
    "bcb_ifdata": f"Fonte: Banco Central do Brasil, IF.data, https://www3.bcb.gov.br/ifdata/\n{ODBL}",
    "corporate_debt": (
        f"Arquivos cvm_cri_* e cvm_cra_*: {CVM}\n"
        "Preços indicativos: ANBIMA, https://www.anbima.com.br/\n"
        "Cadastro de debêntures: SND, https://debentures.prd.anbima.com.br/"
    ),
}


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def pack(source: Path, output: Path, version: str) -> None:
    """Write one archive per source folder and a lock for those exact bytes."""
    files = {
        folder: sorted(file for file in (source / folder).glob(pattern) if file.is_file())
        for folder, pattern in FOLDERS.items()
    }
    for folder, paths in files.items():
        if not paths:
            raise ValueError(f"Nenhum arquivo de dados em {source / folder}")

    output.mkdir(parents=True, exist_ok=True)
    packages = {}
    for folder, paths in files.items():
        archive = output / f"cotinga-{folder}.zip"
        # Parquet and the upstream ZIPs are already compressed.
        with ZipFile(archive, "w", compression=ZIP_STORED) as bundle:
            bundle.writestr("FONTES.txt", NOTICES[folder] + "\n")
            for file in paths:
                bundle.write(file, f"{folder}/{file.name}")
        packages[folder] = sha256(archive)

    lock = {"release": f"dados-{version}", "packages": packages}
    (output / LOCK.name).write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")


def install(target: Path = PUBLIC_DATA, lock_path: Path = LOCK) -> None:
    """Verify every archive and stage its contents before installing files."""
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    target.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target, prefix=".packages-") as temporary:
        staging = Path(temporary)
        for folder, digest in lock["packages"].items():
            pattern = FOLDERS[folder]
            archive = staging / f"cotinga-{folder}.zip"
            url = f"{RELEASES}/{lock['release']}/{archive.name}"
            print(f"Baixando {archive.name}…", flush=True)
            with urlopen(url, timeout=60) as response, archive.open("wb") as file:
                shutil.copyfileobj(response, file)
            if sha256(archive) != digest:
                raise ValueError(f"SHA-256 inválido para {archive.name}")
            (staging / folder).mkdir()
            with ZipFile(archive) as bundle:
                for name in bundle.namelist():
                    if name == "FONTES.txt":
                        continue
                    directory, separator, filename = name.partition("/")
                    if (
                        not separator
                        or directory != folder
                        or "/" in filename
                        or "\\" in filename
                        or not fnmatchcase(filename, pattern)
                    ):
                        raise ValueError(f"Caminho inválido em {archive.name}: {name}")
                    with bundle.open(name) as src, (staging / folder / filename).open("xb") as dest:
                        shutil.copyfileobj(src, dest)
            archive.unlink()

        for folder in lock["packages"]:
            (target / folder).mkdir(exist_ok=True)
            for file in (staging / folder).iterdir():
                file.replace(target / folder / file.name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepara ou instala os pacotes de dados do Cotinga.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install", help="Baixa e confere os pacotes fixados no manifesto.")
    build = commands.add_parser("pack", help="Gera os ZIPs e o manifesto SHA-256.")
    build.add_argument("version", help="Versão dos dados, por exemplo 1.0.0.")
    build.add_argument("output", type=Path)
    build.add_argument("--source", type=Path, default=PUBLIC_DATA)
    args = parser.parse_args()
    if args.command == "pack":
        pack(args.source, args.output, args.version)
    else:
        install()


if __name__ == "__main__":
    main()
