"""Constantes partagées, chemins et petites fonctions utilitaires."""
from pathlib import Path
import hashlib
import json
import os

BASE = Path(__file__).resolve().parent.parent
RAW_CSV = BASE / "data/raw/apartments_100K.csv"
CLEAN_CSV = BASE / "data/clean.csv"
MODEL_NAME = "LoyerLens"
TARGET = "price"

# Variables utilisées par le modèle (price_display est exclu : fuite de la cible).
NUMERIC = ["square_feet", "bedrooms", "bathrooms", "latitude", "longitude",
           "n_amenities", "listing_month"]
FLAGS = ["has_photo_yes", "has_photo_thumb", "pets_cats", "pets_dogs",
         "fee_yes", "amen_parking", "amen_pool", "amen_gym", "amen_washer_dryer",
         "amen_dishwasher", "amen_ac", "amen_patio", "amen_refrigerator"]
CATEGORICAL = ["state"]
FEATURES = NUMERIC + FLAGS + CATEGORICAL

# Champs saisis par l'utilisateur (avant ingénierie des variables).
INPUT_FIELDS = ["square_feet", "bedrooms", "bathrooms", "latitude", "longitude",
                "cityname", "state", "amenities", "pets_allowed", "has_photo", "fee"]


def config():
    return json.loads((BASE / "config.json").read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tracking_uri():
    return os.getenv("MLFLOW_TRACKING_URI", "sqlite:///" + str(BASE / "mlflow.db").replace("\\", "/"))


def save_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
