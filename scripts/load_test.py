"""Mesure la latence p50/p95/p99 de POST /api/v1/estimations (KPI : p95 < 300 ms).

Usage : python scripts/load_test.py --url http://localhost:8000 --n 300
"""
import argparse
import json
import random
import statistics
import time

import requests

CITIES = [("Seattle", "WA", 47.61, -122.33), ("Austin", "TX", 30.27, -97.74), ("Chicago", "IL", 41.88, -87.63),
          ("Denver", "CO", 39.74, -104.99), ("Atlanta", "GA", 33.75, -84.39), ("Boston", "MA", 42.36, -71.06)]


def main(url, n, email, password):
    s = requests.Session()
    s.post(f"{url}/api/v1/auth/register", json={"email": email, "password": password, "consentement": True})
    tok = s.post(f"{url}/api/v1/auth/login", json={"email": email, "password": password}).json()["access_token"]
    s.headers["Authorization"] = f"Bearer {tok}"
    rng = random.Random(0)
    times, errors = [], 0
    for _ in range(n):
        city, state, lat, lon = rng.choice(CITIES)
        body = {"square_feet": rng.randint(400, 1800), "bedrooms": rng.randint(0, 3), "bathrooms": rng.choice([1, 1.5, 2]),
                "latitude": lat + rng.uniform(-.05, .05), "longitude": lon + rng.uniform(-.05, .05), "cityname": city,
                "state": state, "amenities": rng.sample(["Parking", "Pool", "Gym", "Dishwasher", "AC"], 2)}
        t = time.perf_counter()
        r = s.post(f"{url}/api/v1/estimations", json=body)
        times.append((time.perf_counter() - t) * 1000)
        errors += r.status_code != 201
    q = statistics.quantiles(times, n=100)
    out = {"n": n, "errors": errors, "p50_ms": round(q[49], 1), "p95_ms": round(q[94], 1), "p99_ms": round(q[98], 1),
           "kpi_p95_lt_300ms": q[94] < 300}
    print(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--n", type=int, default=300)
    p.add_argument("--email", default="charge@example.com")
    p.add_argument("--password", default="mot-de-passe-de-charge")
    a = p.parse_args()
    main(a.url, a.n, a.email, a.password)
