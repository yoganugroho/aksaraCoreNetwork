"""
publishing event types (SPEC-publishing R2-R5). Ids only; `indexing`
subscribes to the article ones.

Imported by `app.events` while editorial-workflow is still loading, so the
names are spelled out here (the same as the constants in
`editorial_workflow.transitions`, which a test checks).
"""

from app.events.registry import FIELD_NAMES, UUID, register_event_type

ARTICLE_SCHEDULED = "publishing.article.scheduled"
ARTICLE_UNSCHEDULED = "publishing.article.unscheduled"
ARTICLE_PUBLISHED = "publishing.article.published"
ARTICLE_UPDATED = "publishing.article.updated"
ARTICLE_WITHDRAWN = "publishing.article.withdrawn"
ISSUE_PUBLISHED = "publishing.issue.published"

for _name in (
    ARTICLE_SCHEDULED,
    ARTICLE_UNSCHEDULED,
    ARTICLE_PUBLISHED,
    ARTICLE_WITHDRAWN,
):
    register_event_type(_name, {"article_id": UUID}, author_visible=True)
# The changed fields, by name (R3), like journal-setup's settings event
register_event_type(
    ARTICLE_UPDATED, {"article_id": UUID, "fields": FIELD_NAMES}, author_visible=True
)
register_event_type(ISSUE_PUBLISHED, {"issue_id": UUID}, author_visible=True)
