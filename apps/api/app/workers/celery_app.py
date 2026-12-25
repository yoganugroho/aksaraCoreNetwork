"""
Celery application configuration.
The broker is Redis. There is no result backend: nothing reads results, and
with one, queueing work while Redis is down froze the API for 20 seconds.
"""

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

celery_app = Celery(
    "aksara",
    broker=settings.redis_url,
    include=[
        "app.workers.ai_tasks",
        "app.workers.notification_tasks",
        "app.workers.event_tasks",
        "app.workers.queue_tasks",
        "app.workers.file_tasks",
        "app.workers.submission_tasks",
        "app.workers.peer_review_tasks",
        "app.workers.production_tasks",
        "app.workers.workflow_tasks",
        "app.workers.indexing_tasks",
        "app.workers.import_tasks",
        "app.workers.pool_tasks",
        "app.workers.demo_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    # Task routing
    task_routes={
        "app.workers.ai_tasks.*": {"queue": "ai"},
        # Separate queue so email never waits behind a long AI review
        "app.workers.notification_tasks.*": {"queue": "notifications"},
        # Event handlers (SPEC-events R5)
        "app.workers.event_tasks.*": {"queue": "events"},
        # Sending the work saved by enqueue() (services/task_queue.py)
        "app.workers.queue_tasks.*": {"queue": "events"},
        # Review copies: strip, check and scan PDFs (SPEC-files R4)
        "app.workers.file_tasks.*": {"queue": "files"},
        "app.workers.submission_tasks.*": {"queue": "events"},
        "app.workers.peer_review_tasks.*": {"queue": "events"},
        "app.workers.production_tasks.*": {"queue": "events"},
        # The AI submission check (editorial-workflow W5)
        "app.workers.workflow_tasks.*": {"queue": "ai"},
        # Crossref and DOAJ deposits (tasks/indexing X11): a slow remote never
        # delays email or AI jobs
        "app.workers.indexing_tasks.*": {"queue": "indexing"},
        # Calls to the reviewer network, another slow remote
        "app.workers.pool_tasks.*": {"queue": "indexing"},
        # OJS imports (tasks/ojs-import OI6): one can run for an hour
        "app.workers.import_tasks.*": {"queue": "imports"},
        # The public demo's nightly reset (demo-mode §5.4); no-op elsewhere
        "app.workers.demo_tasks.*": {"queue": "events"},
    },
    # Retry policy
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Redis hands a task out again when it isn't finished after this many
    # seconds, retry countdowns included. Longer than the longest countdown
    # (2 hours), so waiting work isn't done twice.
    broker_transport_options={"visibility_timeout": 3 * 3600},
    worker_prefetch_multiplier=1,  # One task at a time per worker (AI tasks are heavy)
    # Run by the separate `beat` service (make dev-beat; docker-compose.prod.yml)
    beat_schedule={
        "events-sweep-outbox": {
            "task": "app.workers.event_tasks.sweep_outbox",
            "schedule": 60.0,
        },
        "queue-sweep": {
            "task": "app.workers.queue_tasks.sweep_queued",
            "schedule": 60.0,
        },
        "events-cleanup-outbox": {
            "task": "app.workers.event_tasks.cleanup_outbox",
            "schedule": crontab(hour=3, minute=30),
        },
        "peer-review-reminders": {
            "task": "app.workers.peer_review_tasks.send_reminders",
            "schedule": crontab(hour=6, minute=0),
        },
        # The 7-day author reminder (SPEC-production R5)
        "production-reminders": {
            "task": "app.workers.production_tasks.send_reminders",
            "schedule": crontab(hour=6, minute=15),
        },
        # Deposits still SUBMITTED a day later (tasks/indexing X11)
        "indexing-recheck-submitted": {
            "task": "app.workers.indexing_tasks.recheck_submitted",
            "schedule": crontab(hour=5, minute=0),
        },
        # ARN's event queue, for installs ARN can't reach (SPEC-pool-connector
        # R6); does nothing with feature_reviewer_pool off
        "pool-connector-poll-events": {
            "task": "app.workers.pool_tasks.poll_events",
            "schedule": 300.0,
        },
        "submissions-expire-coauthor-confirmations": {
            "task": "app.workers.submission_tasks.expire_coauthor_confirmations",
            "schedule": crontab(hour=4, minute=0),
        },
        # Wipe and reseed the public demo; does nothing unless
        # FEATURE_DEMO_MODE and DEMO_AUTO_RESET are both on
        "demo-nightly-reset": {
            "task": "app.workers.demo_tasks.nightly_reset",
            "schedule": crontab(hour=3, minute=0),
        },
    },
)
