"""Simule des labels différés : des annonces du jeu de test sont estimées via l'API,
puis leur loyer réel est renvoyé comme retour. Sert à la démonstration de la vue analyste.

Usage : python scripts/simulate_feedback.py --url http://localhost:8000 --n 150
"""
import argparse
import json
import math

import pandas as pd
import requests

from loyer.common import CLEAN_CSV, config
from loyer.model import split_frame


def main(url, n, email, password):
    s = requests.Session()
    s.post(f"{url}/api/v1/auth/register", json={"email": email, "password": password, "consentement": True})
    tok = s.post(f"{url}/api/v1/auth/login", json={"email": email, "password": password}).json()["access_token"]
    s.headers["Authorization"] = f"Bearer {tok}"
    *_, test = split_frame(pd.read_csv(CLEAN_CSV), config()["seed"])
    sample = test.sample(n=n, random_state=3)
    sent = 0
    for _, r in sample.iterrows():
        amen = [] if not isinstance(r.amenities, str) else [a for a in r.amenities.split(",") if a]
        pets = [] if not isinstance(r.pets_allowed, str) else [p for p in r.pets_allowed.split(",") if p in ("Cats", "Dogs")]
        body = {"square_feet": r.square_feet, "bedrooms": int(r.bedrooms), "bathrooms": math.floor(r.bathrooms * 2) / 2,
                "latitude": r.latitude, "longitude": r.longitude, "cityname": r.cityname, "state": r.state,
                "amenities": amen, "pets_allowed": pets, "has_photo": r.has_photo, "fee": r.fee == "Yes"}
        e = s.post(f"{url}/api/v1/estimations", json=body)
        if e.status_code != 201:
            continue
        s.post(f"{url}/api/v1/estimations/{e.json()['id']}/feedback", json={"loyer_reel": float(r.price)})
        sent += 1
    print(json.dumps({"retours_envoyes": sent}))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--n", type=int, default=150)
    p.add_argument("--email", default="terrain@example.com")
    p.add_argument("--password", default="retours-terrain-demo")
    a = p.parse_args()
    main(a.url, a.n, a.email, a.password)
