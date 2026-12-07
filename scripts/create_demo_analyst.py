"""Crée un compte de démonstration et lui donne le rôle « analyste » (identifiants admin lus dans .env).

Usage : python scripts/create_demo_analyst.py --email demo@example.com --password <mot de passe de test>
"""
import argparse
from pathlib import Path

import requests


def env():
    return dict(line.split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line and not line.startswith("#"))


def main(url, email, password):
    e = env()
    requests.post(f"{url}/api/v1/auth/register", json={"email": email, "password": password, "consentement": True}, timeout=10)
    adm = requests.post(f"{url}/api/v1/auth/login", json={"email": e["ADMIN_EMAIL"], "password": e["ADMIN_PASSWORD"]}, timeout=10).json()
    me = requests.post(f"{url}/api/v1/auth/login", json={"email": email, "password": password}, timeout=10).json()
    uid = requests.get(f"{url}/api/v1/me", headers={"Authorization": f"Bearer {me['access_token']}"}, timeout=10).json()["id"]
    r = requests.patch(f"{url}/api/v1/users/{uid}/role", json={"role": "analyste"},
                       headers={"Authorization": f"Bearer {adm['access_token']}"}, timeout=10)
    print(r.status_code, r.json())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--email", default="demo@example.com")
    p.add_argument("--password", required=True)
    a = p.parse_args()
    main(a.url, a.email, a.password)
