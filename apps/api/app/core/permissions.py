"""
Journal permission table (SPEC-journal-access R3), kept as data.

Routers declare which roles a guard accepts; who may grant which staff
role is decided here and nowhere else, so the table and its tests stay
the single source of truth.
"""

from app.models.journal_membership import RoleEnum

# Roles managed through the journal staff API. REVIEWER and AUTHOR
# memberships are created by the peer-review and submissions workflows.
STAFF_ROLES: frozenset[RoleEnum] = frozenset(
    {
        RoleEnum.JOURNAL_MANAGER,
        RoleEnum.EDITOR_IN_CHIEF,
        RoleEnum.ASSOCIATE_EDITOR,
    }
)

# Staff role -> journal roles allowed to add or remove it. SUPER_ADMIN may
# manage every staff role and is handled by can_manage_role.
GRANTABLE_BY: dict[RoleEnum, frozenset[RoleEnum]] = {
    RoleEnum.JOURNAL_MANAGER: frozenset({RoleEnum.JOURNAL_MANAGER}),
    RoleEnum.EDITOR_IN_CHIEF: frozenset({RoleEnum.JOURNAL_MANAGER}),
    RoleEnum.ASSOCIATE_EDITOR: frozenset(
        {RoleEnum.JOURNAL_MANAGER, RoleEnum.EDITOR_IN_CHIEF}
    ),
}


def can_manage_role(
    caller_roles: set[RoleEnum] | frozenset[RoleEnum],
    target: RoleEnum,
    *,
    is_platform_admin: bool,
) -> bool:
    """Whether a caller holding caller_roles in a journal may add or remove target there."""
    if target not in STAFF_ROLES:
        return False
    if is_platform_admin:
        return True
    return bool(GRANTABLE_BY[target] & set(caller_roles))
