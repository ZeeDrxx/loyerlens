# LoyerLens — estimation et comparaison de loyers

Projet de contrôle du module **Développement et déploiement d'applications intelligentes** (EMSI, S9).
Sujet 14 : *Estimation et comparaison de loyers immobiliers*.
Équipe : Zayd Bentalha, Racha Kebiri et Hajar Zaitouni.

LoyerLens fait quatre choses :
- il estime le loyer mensuel d'un logement, avec un **intervalle à 80 %** ;
- il montre **5 biens comparables** sur une carte ;
- il explique les facteurs de l'estimation (**SHAP**, en %) ;
- il **signale les logements éloignés des données d'apprentissage** (fiable / prudence / hors domaine).

Documents :

- rapport académique : [`docs/rapport.pdf`](docs/rapport.pdf) ;
- affiche d'architecture (A4 paysage) : [`docs/architecture/LoyerLens_Architecture.pdf`](docs/architecture/LoyerLens_Architecture.pdf) ;
- soutenance (20 diapositives) : [`docs/soutenance/LoyerLens_Soutenance.html`](docs/soutenance/LoyerLens_Soutenance.html), version PDF à côté.

![Architecture de LoyerLens](docs/architecture/LoyerLens_Architecture.png)

## Résultats (jeu de test, 12 652 annonces jamais vues)

| Indicateur | Modèle (HistGradientBoosting) | Référence prix/pi² de la ville | Objectif |
|---|---|---|---|
| MAE | **183 $** | 344 $ | ≤ 0,8 × référence ✅ (ratio 0,53) |
| Erreur médiane | 112 $ | 221 $ | — |
| MAPE | 11,8 % | 22,9 % | — |
| R² | 0,82 | 0,51 | — |
| Couverture de l'intervalle 80 % | **80,2 %** | — | 75–85 % ✅ |
| MAE signalés / non signalés | **1,78** | — | ≥ 1,5 ✅ |
| Villes (n ≥ 30) pires que la référence | 1 sur 88 (Madison, WI) | — | 0 ❌ (analysé dans le rapport) |
| États pires que la référence | 0 sur 37 | — | ✅ |

La p95 de latence de `POST /api/v1/estimations` est mesurée par `scripts/load_test.py` (voir le rapport).

## Architecture

```
Hors ligne                    CI/CD (GitHub Actions)             En service (Docker Compose)
UCI ─► validate ─► clean ─►   ruff ─► pytest ─► dvc repro ─►     ui (Streamlit) ─► api (FastAPI) ─► db (PostgreSQL)
       (Pandera)   train ─►   promote ─► docker build ─►                              │  /metrics
       MLflow ◄─── evaluate   GHCR (tag = SHA du commit)          prometheus ◄────────┘ ─► grafana
       (registre, quality_gate, alias champion/previous)          loyers réels (feedback) ─► MAE par version
```

| Brique | Rôle |
|---|---|
| `loyer/data.py` | contrats Pandera (brut et nettoyé), nettoyage, `build_features` partagé entre entraînement et service |
| `loyer/model.py` | référence prix/pi², pipelines, intervalle conforme, comparables (BallTree haversine), OOD (kNN + Isolation Forest + plages + zone), SHAP |
| `loyer/train.py` / `evaluate.py` / `promote.py` | comparaison sur la validation, test ouvert une seule fois, quality gate, promotion explicite |
| `loyer/flow.py` | flux Prefect validate → clean → train → evaluate (aucune promotion automatique) |
| `loyer/api/` | FastAPI : JWT (30 min), argon2, rôles utilisateur / analyste / admin, SQLAlchemy et Alembic, Prometheus |
| `ui/app.py` | Streamlit et Folium : connexion, estimation, résultat, historique, vue analyste |
| `loyer/monitor.py` | rapport de dérive Evidently et test KS avec correction de Bonferroni |

## Démarrage rapide

```bash
python -m venv .venv && . .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -r requirements-lock.txt
dvc repro                                          # télécharge UCI, valide, nettoie, entraîne, évalue
python -m loyer.promote --version "$(python -c 'import json;print(json.load(open("reports/candidate.json"))["version"])')"
pytest -q && ruff check .
cp .env.example .env                               # puis remplacer chaque secret
docker compose up -d --build
```

| Service | URL |
|---|---|
| Interface | http://localhost:8501 |
| API et documentation | http://localhost:8000/docs |
| Prometheus | http://localhost:9090 |
| Grafana (tableau « LoyerLens — service ») | http://localhost:3000 |

Le compte admin est créé au démarrage à partir de `ADMIN_EMAIL` et `ADMIN_PASSWORD`. Un admin attribue le rôle `analyste` avec `PATCH /api/v1/users/{id}/role`.

## API

| Méthode | Route | Accès |
|---|---|---|
| POST | `/api/v1/auth/register`, `/api/v1/auth/login` | public (consentement obligatoire) |
| GET / DELETE | `/api/v1/me` | connecté (DELETE = droit à l'effacement) |
| POST / GET | `/api/v1/estimations` | connecté |
| GET | `/api/v1/estimations/{id}` | propriétaire, analyste, admin |
| POST | `/api/v1/estimations/{id}/feedback` | propriétaire (loyer réel = label différé) |
| GET | `/api/v1/analytics/zones`, `/api/v1/analytics/feedback` | analyste, admin |
| GET | `/api/v1/model` | connecté |
| GET | `/health`, `/ready`, `/metrics` | exploitation |

## Exploitation

- **Retour arrière** : la CI publie une image par commit (`ghcr.io/zeedrxx/loyerlens:api-<sha>`). Pour revenir en arrière, on redéploie l'image précédente : `API_IMAGE=ghcr.io/zeedrxx/loyerlens:api-<sha précédent> docker compose up -d api`. Dans MLflow, l'alias `previous` garde la version d'avant.
- **Alertes** (`monitoring/alerts.yml`) : p95 > 300 ms, plus de 2 % de 5xx, plus de 20 % d'estimations hors domaine.
- **Dérive** : `python -m loyer.monitor [--current export.csv]` produit `reports/drift.html`. La qualité réelle se lit uniquement sur les loyers réels reçus (`/api/v1/analytics/feedback`).

## Données et licence

Source : Apartment for Rent Classified, UCI Machine Learning Repository, 2019, DOI [10.24432/C5X623](https://doi.org/10.24432/C5X623), sous licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Ce sont des annonces américaines de 2019 : les estimations sont indicatives et ne s'appliquent pas au marché marocain. Les données ne sont pas versionnées dans Git : `dvc repro` les télécharge.

Code : licence MIT.
