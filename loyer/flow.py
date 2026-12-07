"""Orchestration Prefect : validate → clean → train → evaluate. Jamais de promotion automatique."""
from prefect import flow, task

from .clean import main as clean
from .evaluate import main as evaluate
from .train import main as train
from .validate import main as validate


@task(retries=1, retry_delay_seconds=2)
def validate_task():
    return validate()


@task(retries=0)
def clean_task():
    return clean()


@task(retries=0)
def train_task():
    # Pas de retry : éviter des doublons d'expériences et de versions MLflow.
    return train()


@task(retries=0)
def evaluate_task():
    return evaluate()


@flow(name="loyerlens-training", log_prints=True)
def pipeline():
    validate_task()
    clean_task()
    train_task()
    return evaluate_task()


if __name__ == "__main__":
    pipeline()
