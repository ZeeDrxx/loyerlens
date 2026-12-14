# Une image par service, construites depuis la même base :
#   docker build --target auth -t loyerlens-auth .
#   docker build --target estimation -t loyerlens-estimation .
#   docker build --target history -t loyerlens-history .
FROM python:3.12-slim AS base
LABEL org.opencontainers.image.source="https://github.com/ZeeDrxx/loyerlens" org.opencontainers.image.licenses="MIT"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir -r requirements-runtime.txt
COPY loyer ./loyer
COPY config.json ./
RUN useradd --uid 10001 --create-home appuser && mkdir -p /app/.state && chown -R appuser /app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"

# Service auth : comptes et jetons. Sa base : loyerlens_auth.
FROM base AS auth
COPY alembic.ini ./
COPY migrations/auth ./migrations/auth
USER appuser
CMD ["sh", "-c", "alembic -n auth upgrade head && exec uvicorn loyer.services.auth:app --host 0.0.0.0 --port 8000"]

# Service estimation : sans état, embarque le modèle champion figé (pas d'accès MLflow en production).
FROM base AS estimation
COPY artifacts/champion.joblib artifacts/manifest.json ./artifacts/
COPY reports/evaluation.json ./reports/
USER appuser
# Un worker par conteneur : on réplique des conteneurs plutôt que des processus (compteurs Prometheus propres).
CMD ["uvicorn", "loyer.services.estimation:app", "--host", "0.0.0.0", "--port", "8000"]

# Service historique : estimations, loyers réels, analyses. Sa base : loyerlens_history.
FROM base AS history
COPY alembic.ini ./
COPY migrations/history ./migrations/history
COPY reports/erreur_par_etat.csv ./reports/
USER appuser
CMD ["sh", "-c", "alembic -n history upgrade head && exec uvicorn loyer.services.history:app --host 0.0.0.0 --port 8000"]
