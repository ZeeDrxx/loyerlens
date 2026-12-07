# Contribuer à LoyerLens

## Branches
- `main` : version livrée, protégée, une étiquette par semaine (`v0.1` … `v1.0`).
- `dev` : intégration. Toute tâche part de `dev`.
- Branche de tâche : `type/sN-sujet`, par ex. `feat/s2-api-estimations`, `fix/s3-ood-zone`, `docs/s5-rapport`.
  Types : `feat`, `fix`, `data`, `model`, `ops`, `test`, `docs`, `chore`.

## Une tâche = une pull request relue
1. `git switch dev && git pull && git switch -c feat/s2-...`
2. Commits courts au présent : `feat(api): ajoute POST /estimations`.
3. Avant de pousser : `ruff check .` puis `pytest -q` (la CI refait les deux).
4. PR vers `dev`, un relecteur du trinôme au minimum, CI verte obligatoire.
5. Fin de semaine : PR `dev → main`, étiquette `vX.Y`.

## Règles
- Jamais de secret dans Git : `.env` est ignoré, partir de `.env.example`.
- Jamais de données dans Git : `dvc repro` les télécharge (UCI, CC BY 4.0).
- Le jeu de test n'est ouvert que par `loyer.evaluate`.
- Une version n'est promue que si `quality_gate=passed` (`python -m loyer.promote --version N`).
