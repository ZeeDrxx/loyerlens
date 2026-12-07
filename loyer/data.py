"""Lecture, contrats Pandera, nettoyage et ingénierie des variables.

Le même `build_features` sert à l'entraînement et à l'API : pas d'écart
entre la préparation hors ligne et en service (training/serving skew).
"""
import numpy as np
import pandas as pd
import pandera.pandas as pa

from .common import CATEGORICAL, FEATURES, FLAGS, NUMERIC, config

AMENITY_FLAGS = {
    "amen_parking": "Parking", "amen_pool": "Pool", "amen_gym": "Gym",
    "amen_washer_dryer": "Washer Dryer", "amen_dishwasher": "Dishwasher",
    "amen_ac": "AC", "amen_patio": "Patio/Deck", "amen_refrigerator": "Refrigerator",
}
US_STATES = sorted("""AK AL AR AZ CA CO CT DC DE FL GA HI IA ID IL IN KS KY LA MA MD ME MI MN MO MS MT NC ND NE
NH NJ NM NV NY OH OK OR PA RI SC SD TN TX UT VA VT WA WI WV WY""".split())

RAW_COLUMNS = ["id", "category", "title", "body", "amenities", "bathrooms", "bedrooms", "currency",
               "fee", "has_photo", "pets_allowed", "price", "price_display", "price_type",
               "square_feet", "address", "cityname", "state", "latitude", "longitude", "source", "time"]

# Contrat sur le brut : structure et types seulement (les valeurs aberrantes sont traitées au nettoyage).
RAW_SCHEMA = pa.DataFrameSchema(
    {
        "id": pa.Column("int64"),  # doublons possibles dans la source : retirés au nettoyage
        "price": pa.Column(float, nullable=True),
        "square_feet": pa.Column(float, nullable=True),
        "bedrooms": pa.Column(float, nullable=True),
        "bathrooms": pa.Column(float, nullable=True),
        "latitude": pa.Column(float, nullable=True),
        "longitude": pa.Column(float, nullable=True),
        "time": pa.Column("int64", pa.Check.gt(0)),
        "price_type": pa.Column(str, nullable=True),
        "currency": pa.Column(str, nullable=True),
    },
    strict=False,
    coerce=True,
)


def clean_schema():
    cfg = config()
    return pa.DataFrameSchema(
        {
            "price": pa.Column(float, pa.Check.in_range(cfg["price_min"], cfg["price_max"])),
            "square_feet": pa.Column(float, pa.Check.in_range(cfg["sqft_min"], cfg["sqft_max"])),
            "bedrooms": pa.Column(float, pa.Check.in_range(0, 9)),
            "bathrooms": pa.Column(float, pa.Check.in_range(0.5, 9)),
            "latitude": pa.Column(float, pa.Check.in_range(18, 72)),
            "longitude": pa.Column(float, pa.Check.in_range(-170, -60)),
            "state": pa.Column(str, pa.Check.isin(US_STATES)),
            "cityname": pa.Column(str, pa.Check.str_length(1, 80)),
            "time": pa.Column("int64"),
        },
        strict=False,
        coerce=True,
        unique=["id"],
    )


def read_raw(path):
    df = pd.read_csv(path, sep=";", encoding="cp1252", low_memory=False, on_bad_lines="skip")
    df = df[[c for c in RAW_COLUMNS if c in df.columns]]
    for col in ["price", "square_feet", "bedrooms", "bathrooms", "latitude", "longitude", "time", "id"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["id", "time"])
    df["id"] = df["id"].astype("int64")
    df["time"] = df["time"].astype("int64")
    return RAW_SCHEMA.validate(df)


def clean(raw):
    """Filtre le périmètre (loyer mensuel USD) et retire incohérences et doublons."""
    cfg = config()
    steps = {"brut": len(raw)}
    df = raw[(raw["price_type"] == "Monthly") & (raw["currency"] == "USD")].copy()
    steps["mensuel_usd"] = len(df)
    df = df[df["category"].astype(str).str.startswith("housing/rent")]
    df = df.dropna(subset=["price", "square_feet", "bedrooms", "bathrooms", "latitude", "longitude", "cityname", "state"])
    steps["sans_manquants_critiques"] = len(df)
    df = df[df["state"].isin(US_STATES)]
    df = df[df["price"].between(cfg["price_min"], cfg["price_max"])
            & df["square_feet"].between(cfg["sqft_min"], cfg["sqft_max"])
            & df["bedrooms"].between(0, 9) & df["bathrooms"].between(0.5, 9)
            & df["latitude"].between(18, 72) & df["longitude"].between(-170, -60)]
    # Prix au pied carré extrême = saisie erronée probable (ex. loyer annuel ou surface fausse).
    ppsf = df["price"] / df["square_feet"]
    df = df[ppsf.between(0.2, 12)]
    steps["bornes_metier"] = len(df)
    df = df.drop_duplicates(subset=["id"])
    df = df.drop_duplicates(subset=["latitude", "longitude", "price", "square_feet", "bedrooms", "bathrooms"])
    steps["sans_doublons"] = len(df)
    keep = ["id", "price", "square_feet", "bedrooms", "bathrooms", "latitude", "longitude", "cityname",
            "state", "amenities", "pets_allowed", "has_photo", "fee", "time"]
    df = df[keep].reset_index(drop=True)
    df["cityname"] = df["cityname"].astype(str).str.strip()
    return clean_schema().validate(df), steps


def zone_of(frame):
    return frame["cityname"].astype(str) + ", " + frame["state"].astype(str)


def build_features(frame):
    """Transforme les champs saisis en variables du modèle (identique hors ligne et en ligne)."""
    out = pd.DataFrame(index=frame.index)
    for col in ["square_feet", "bedrooms", "bathrooms", "latitude", "longitude"]:
        out[col] = pd.to_numeric(frame[col], errors="coerce").astype(float)
    amen = frame.get("amenities", pd.Series("", index=frame.index)).fillna("").astype(str)
    tokens = amen.apply(lambda s: {t.strip() for t in s.split(",") if t.strip() and t.strip().lower() != "null"})
    out["n_amenities"] = tokens.apply(len).astype(float)
    for flag, label in AMENITY_FLAGS.items():
        out[flag] = tokens.apply(lambda t, lab=label: float(lab in t))
    photo = frame.get("has_photo", pd.Series("No", index=frame.index)).fillna("No").astype(str)
    out["has_photo_yes"] = (photo == "Yes").astype(float)
    out["has_photo_thumb"] = (photo == "Thumbnail").astype(float)
    pets = frame.get("pets_allowed", pd.Series("", index=frame.index)).fillna("").astype(str)
    out["pets_cats"] = pets.str.contains("Cats").astype(float)
    out["pets_dogs"] = pets.str.contains("Dogs").astype(float)
    fee = frame.get("fee", pd.Series("No", index=frame.index)).fillna("No").astype(str)
    out["fee_yes"] = (fee == "Yes").astype(float)
    if "time" in frame:
        months = pd.to_datetime(pd.to_numeric(frame["time"], errors="coerce"), unit="s").dt.month
        out["listing_month"] = months.astype(float)
    else:
        out["listing_month"] = np.nan
    out["state"] = frame["state"].astype(str)
    assert set(NUMERIC + FLAGS + CATEGORICAL) == set(out.columns)
    return out[FEATURES]
