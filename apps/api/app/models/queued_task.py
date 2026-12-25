"""
Work saved for a Celery task (app/services/task_queue.py): the row is written
in the caller's transaction and deleted once the task has been sent.
"""

from __future__ import annotations

import uuid

from sqlalchemy import String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class QueuedTask(Base):
    __tablename__ = "queued_tasks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # The Celery task's name; renaming one orphans its unsent rows
    task: Mapped[str] = mapped_column(String(200), nullable=False)
    # JSON list, encrypted: it can hold guidelines, names or an email with a token
    args: Mapped[str] = mapped_column(Text, nullable=False)

    def __repr__(self) -> str:
        return f"<QueuedTask {self.task}>"
