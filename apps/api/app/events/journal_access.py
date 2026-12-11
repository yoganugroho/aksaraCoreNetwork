"""
journal-access event types (SPEC-events R7; journal-access v2 delta 3).

Staff changes happen in a journal; SUPER_ADMIN changes are platform events
(journal_id empty) made from the command line, so their actor is SYSTEM.
"""

from app.events.registry import USER_ID, UUID, enum_of, register_event_type
from app.models.journal_membership import RoleEnum

MEMBERSHIP_ADDED = "journal_access.membership.added"
MEMBERSHIP_REMOVED = "journal_access.membership.removed"
# The last JOURNAL_MANAGER, removed by a SUPER_ADMIN with force
MEMBERSHIP_FORCE_REMOVED = "journal_access.membership.force_removed"
PLATFORM_ADMIN_GRANTED = "journal_access.platform_admin.granted"
PLATFORM_ADMIN_REVOKED = "journal_access.platform_admin.revoked"

_MEMBERSHIP = {"membership_id": UUID, "user_id": USER_ID, "role": enum_of(*RoleEnum)}

for _name in (MEMBERSHIP_ADDED, MEMBERSHIP_REMOVED, MEMBERSHIP_FORCE_REMOVED):
    register_event_type(_name, _MEMBERSHIP)
for _name in (PLATFORM_ADMIN_GRANTED, PLATFORM_ADMIN_REVOKED):
    register_event_type(_name, {"user_id": USER_ID})
