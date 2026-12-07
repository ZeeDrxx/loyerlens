"""Étape DVC « clean » : périmètre, bornes métier, doublons ; journal des lignes retirées."""
from .common import BASE, CLEAN_CSV, RAW_CSV, digest, save_json
from .data import clean, read_raw


def main():
    df, steps = clean(read_raw(RAW_CSV))
    CLEAN_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(CLEAN_CSV, index=False)
    report = {"steps": steps, "rows": len(df), "states": int(df["state"].nunique()),
              "cities": int(df["cityname"].nunique()), "sha256": digest(CLEAN_CSV),
              "price_median": float(df["price"].median())}
    save_json(BASE / "reports/cleaning.json", report)
    print(report)
    return report


if __name__ == "__main__":
    main()
