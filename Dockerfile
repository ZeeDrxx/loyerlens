# Image de service : code + bundle champion figé + rapports d'évaluation (pas d'accès MLflow en production).
FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/ZeeDrxx/loyerlens" org.opencontainers.image.licenses="MIT"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir -r requirements-runtime.txt
COPY loyer ./loyer
COPY migrations ./migrations
COPY alembic.ini config.json ./
COPY artifacts/champion.joblib artifacts/manifest.json ./artifacts/
COPY reports/evaluation.json reports/erreur_par_etat.csv ./reports/
RUN useradd --uid 10001 --create-home appuser && mkdir -p /app/.state && chown -R appuser /app
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
# Un seul worker : les compteurs Prometheus sont propres à chaque processus (sinon mode multiprocess requis).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn loyer.api.main:app --host 0.0.0.0 --port 8000"]
