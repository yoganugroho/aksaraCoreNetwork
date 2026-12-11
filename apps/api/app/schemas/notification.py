import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.notification import EmailStatus


class NotificationResponse(BaseModel):
    """What the bell shows. Delivery details stay out of the user's view."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    subject: str
    body_text: str
    link_path: str | None
    journal_id: uuid.UUID | None
    read_at: datetime | None
    created_at: datetime


class UnreadCount(BaseModel):
    count: int


class EmailStatusResponse(BaseModel):
    notification_id: uuid.UUID
    email_status: EmailStatus
    email_last_error: str | None = None
