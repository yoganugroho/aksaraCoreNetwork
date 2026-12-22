"""
The Celery app for the `beat` service. Beat only puts scheduled tasks on
their queues, by name, so it skips loading the task modules (and the AI, PDF
and storage libraries they bring in): about a third of the memory.
"""

from app.workers.celery_app import celery_app

celery_app.conf.include = ()
