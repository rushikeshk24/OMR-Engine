from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "orgmind",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.tasks.ingestion", "app.tasks.cleaning", "app.tasks.classification", "app.tasks.extraction", "app.tasks.linking", "app.tasks.graph", "app.tasks.embedding", "app.tasks.pipeline"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)


@celery_app.task(name="orgmind.health.ping")
def ping() -> str:
    """Smoke-test Celery task verifying Redis queue worker connectivity."""
    return "pong"
