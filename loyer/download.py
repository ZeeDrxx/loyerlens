"""Téléchargement reproductible du jeu UCI « Apartment for Rent Classified » (CC BY 4.0).

Source : https://archive.ics.uci.edu/dataset/555 — DOI 10.24432/C5X623.
Les données ne sont pas versionnées dans Git : ce script (ou `dvc repro`) les recrée.
"""
import io
import zipfile

import py7zr
import requests

from .common import BASE, RAW_CSV, config, digest


def main(force=False):
    cfg = config()
    if RAW_CSV.exists() and not force:
        print(f"Déjà présent : {RAW_CSV} (sha256 {digest(RAW_CSV)[:12]})")
        return RAW_CSV
    raw_dir = BASE / "data/raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    zip_path = raw_dir / "apartment.zip"
    if not zip_path.exists():
        response = requests.get(cfg["dataset_url"], timeout=120)
        response.raise_for_status()
        zip_path.write_bytes(response.content)
    with zipfile.ZipFile(zip_path) as archive:
        payload = archive.read(cfg["dataset_member"])
    with py7zr.SevenZipFile(io.BytesIO(payload), mode="r") as seven:
        seven.extractall(path=raw_dir)
    extracted = next(p for p in raw_dir.iterdir() if p.suffix == ".csv" and "100K" in p.name)
    extracted.replace(RAW_CSV)
    print(f"Écrit {RAW_CSV} (sha256 {digest(RAW_CSV)[:12]})")
    return RAW_CSV


if __name__ == "__main__":
    main()
