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

La p95 de latence de `POST /api/v1/estimations` (passerelle → historique → estimation → base) est mesurée par `scripts/load_test.py` (voir le rapport).

## Architecture

```
Hors ligne                    CI/CD (GitHub Actions)               En service : microservices (Docker Compose)
UCI ─► validate ─► clean ─►   ruff ─► pytest ─► dvc repro ─►       ui ─► gateway (Nginx) ─┬─► auth ────────► db : loyerlens_auth
       (Pandera)   train ─►   promote ─► 3 images de service ─►                          ├─► history ─────► db : loyerlens_history
       MLflow ◄─── evaluate   test de fumée de la pile ─► GHCR                           │      └─► estimation (sans état, ×N)
       (registre, quality_gate, alias champion/previous)            prometheus ◄── /metrics de chaque service ─► grafana
```

La passerelle est le seul point d'entrée. Chaque service a sa base (ou n'en a pas), vérifie lui-même le jeton JWT et se déploie seul. Le service d'estimation, sans état, se réplique : `docker compose up -d --scale estimation=3`. Les routes `/internal/*` (purge de l'historique à la suppression d'un compte) sont protégées par un jeton interne et jamais publiées par la passerelle.

| Brique | Rôle |
|---|---|
| `loyer/data.py` | contrats Pandera (brut et nettoyé), nettoyage, `build_features` partagé entre entraînement et service |
| `loyer/model.py` | référence prix/pi², pipelines, intervalle conforme, comparables (BallTree haversine), OOD (kNN + Isolation Forest + plages + zone), SHAP |
| `loyer/train.py` / `evaluate.py` / `promote.py` | comparaison sur la validation, test ouvert une seule fois, quality gate, promotion explicite |
| `loyer/flow.py` | flux Prefect validate → clean → train → evaluate (aucune promotion automatique) |
| `loyer/services/` | Microservices FastAPI : `auth` (comptes, JWT 30 min, argon2, rôles), `estimation` (modèle, sans état), `history` (estimations, loyers réels, analyses). Une base par service, Alembic, Prometheus |
| `gateway/` | Passerelle Nginx : point d'entrée unique, routage par préfixe, limite de débit sur la connexion |
| `loyer/maroc.py`, `docs/maroc/` | Pilote Maroc : contrat, protocole de collecte, entraînement et évaluation en dirhams |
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
| API (passerelle) | http://localhost:8000 |
| Documentation par service | http://localhost:8000/docs/auth · /docs/estimation · /docs/history |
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

- **Retour arrière** : la CI publie une image par service et par commit (`ghcr.io/zeedrxx/loyerlens:estimation-<sha>`, `auth-<sha>`, `history-<sha>`, `ui-<sha>`). Pour revenir en arrière sur un seul service : `ESTIMATION_IMAGE=ghcr.io/zeedrxx/loyerlens:estimation-<sha précédent> docker compose up -d estimation`. Dans MLflow, l'alias `previous` garde la version d'avant.
- **Alertes** (`monitoring/alerts.yml`) : p95 > 300 ms, plus de 2 % de 5xx, plus de 20 % d'estimations hors domaine.
- **Dérive** : `python -m loyer.monitor [--current export.csv]` produit `reports/drift.html`. La qualité réelle se lit uniquement sur les loyers réels reçus (`/api/v1/analytics/feedback`).

## Données et licence

Source : Apartment for Rent Classified, UCI Machine Learning Repository, 2019, DOI [10.24432/C5X623](https://doi.org/10.24432/C5X623), sous licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Ce sont des annonces américaines de décembre 2018 à décembre 2019 (déposées à l'UCI le 25/12/2019) : les estimations sont indicatives et ne s'appliquent pas au marché marocain. Le pilote Maroc ([protocole](docs/maroc/PROTOCOLE.md)) prépare un modèle en dirhams à partir d'annonces collectées sans données personnelles. Les données ne sont pas versionnées dans Git : `dvc repro` les télécharge.

Code : © 2026 Zayd Bentalha, Racha Kebiri, Hajar Zaitouni, sous licence [GNU AGPL v3](LICENSE). Vous pouvez utiliser, modifier et redistribuer le code ; si vous le modifiez et le proposez à d'autres, y compris comme service en ligne, vous devez publier vos modifications sous la même licence.
