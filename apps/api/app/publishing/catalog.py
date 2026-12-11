"""Publishing rules kept as data (SPEC-publishing R1-R4; tasks PB2, PB4)."""

from dataclasses import dataclass

from app.models.journal_membership import RoleEnum

# Who runs issues and articles (R1); the workflow rows say the same (manager, EIC)
PUBLISHERS = frozenset({RoleEnum.JOURNAL_MANAGER, RoleEnum.EDITOR_IN_CHIEF})

SOURCES = ("EDITORIAL", "MANUAL", "OJS_IMPORT", "SHEET_IMPORT")

# Articles an import made: published elsewhere already, no DOI deposit
IMPORTED_SOURCES = ("OJS_IMPORT", "SHEET_IMPORT")


@dataclass(frozen=True)
class CheckItem:
    id: str
    label: str


# What an article needs before its issue is published (R4). Adding an item
# is an "ask first" change to the spec.
PUBLISH_CHECK: tuple[CheckItem, ...] = (
    CheckItem("title", "a title in the journal's primary language"),
    CheckItem("contributor", "at least one contributor"),
    CheckItem("license", "a license URL"),
    CheckItem("galley", "a PDF galley"),
    CheckItem("issue", "an issue"),
    CheckItem("translation_approved", "no machine translation left unapproved"),
)

# Imported articles were published elsewhere already; only this applies
# (SPEC-ojs-import R3)
IMPORT_CHECK: tuple[str, ...] = ("title",)
