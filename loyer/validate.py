"""Étape DVC « validate » : contrat Pandera sur le brut + profil de qualité."""
from .common import BASE, RAW_CSV, digest, save_json
from .data import read_raw


def main():
    raw = read_raw(RAW_CSV)
    report = {
        "rows": len(raw),
        "columns": list(raw.columns),
        "sha256": digest(RAW_CSV),
        "missing": {k: int(v) for k, v in raw.isna().sum().items() if v},
        "price_type": raw["price_type"].value_counts(dropna=False).to_dict(),
        "currency": raw["currency"].value_counts(dropna=False).to_dict(),
        "duplicated_ids": int(raw["id"].duplicated().sum()),
        "schema": "RAW_SCHEMA ok",
    }
    save_json(BASE / "reports/data_validation.json", report)
    print({k: v for k, v in report.items() if k != "columns"})
    return report


if __name__ == "__main__":
    main()
