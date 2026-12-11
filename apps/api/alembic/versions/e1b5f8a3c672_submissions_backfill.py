"""submissions backfill

Revision ID: e1b5f8a3c672
Revises: d4a7c2e9b815
Create Date: 2026-11-16 19:00:00.000000

SPEC-submissions R10, task S3: Phase 0 data into the submission rows.

- `manuscripts.authors` (JSONB from AI extraction) → `contributors`, in list
  order: `name` → display name; `email`, `affiliation` and `orcid` when an
  entry has them. ORCID iDs are unverified; one that isn't a valid iD is
  dropped and counted. A plain string entry is taken as the name. Entries
  with no name are skipped and counted.
- `title`, `abstract`, `keywords` → one `manuscript_texts` row, in the
  journal's primary language, or `und` (undetermined) in personal mode.
- Version 1 of a journal manuscript gets `submitted_at` from `created_at` if
  it has none. (The state became SUBMITTED in d4a7c2e9b815.)

Manuscripts that already have contributors, or texts, are left alone, so a
second run adds nothing. The old columns stay; a later release drops them.

Downgrade is a no-op: the rows go when d4a7c2e9b815's downgrade drops the
tables, and nothing here changed a value that existed before.
"""

import json
import re
import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

revision: str = "e1b5f8a3c672"
down_revision: str | Sequence[str] | None = "d4a7c2e9b815"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ORCID = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")
_ORCID_PREFIX = re.compile(r"^https?://(www\.)?orcid\.org/", re.I)


def _orcid(value) -> str | None:
    """A valid iD, bare and uppercase, or None. Kept here: migrations don't import app code."""
    if not isinstance(value, str):
        return None
    orcid = _ORCID_PREFIX.sub("", value.strip()).upper()
    if not _ORCID.fullmatch(orcid):
        return None
    digits = orcid.replace("-", "")
    total = 0
    for d in digits[:-1]:
        total = (total + int(d)) * 2
    check = (12 - total % 11) % 11
    return orcid if digits[-1] == ("X" if check == 10 else str(check)) else None


def _text(value, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()[:limit]


def upgrade() -> None:
    if context.is_offline_mode():
        return  # --sql output: a data backfill needs the rows

    bind = op.get_bind()
    counts = dict.fromkeys(
        (
            "manuscripts",
            "contributors",
            "skipped",
            "orcid_dropped",
            "texts",
            "versions",
        ),
        0,
    )

    # ── authors → contributors ────────────────────────────────────────────
    rows = bind.execute(
        sa.text(
            "SELECT m.id, m.authors FROM manuscripts m"
            " WHERE jsonb_typeof(m.authors) = 'array'"
            " AND NOT EXISTS (SELECT 1 FROM contributors c WHERE c.manuscript_id = m.id)"
            " ORDER BY m.created_at"
        )
    ).all()
    insert_contributor = sa.text(
        "INSERT INTO contributors (id, manuscript_id, position, display_name, email, orcid_id)"
        " VALUES (:id, :manuscript_id, :position, :display_name, :email, :orcid_id)"
    )
    insert_affiliation = sa.text(
        "INSERT INTO contributor_affiliations (id, contributor_id, position, name)"
        " VALUES (:id, :contributor_id, 1, :name)"
    )
    for manuscript_id, authors in rows:
        position = 0
        for entry in authors:
            if isinstance(entry, str):
                entry = {"name": entry}
            name = _text(entry.get("name"), 300) if isinstance(entry, dict) else None
            if name is None:
                counts["skipped"] += 1
                continue
            position += 1
            orcid = _orcid(entry.get("orcid"))
            if entry.get("orcid") and orcid is None:
                counts["orcid_dropped"] += 1
            email = _text(entry.get("email"), 320)
            contributor_id = uuid.uuid4()
            bind.execute(
                insert_contributor,
                {
                    "id": contributor_id,
                    "manuscript_id": manuscript_id,
                    "position": position,
                    "display_name": name,
                    "email": email if email and "@" in email else None,
                    "orcid_id": orcid,
                },
            )
            affiliation = _text(entry.get("affiliation"), 500)
            if affiliation:
                bind.execute(
                    insert_affiliation,
                    {
                        "id": uuid.uuid4(),
                        "contributor_id": contributor_id,
                        "name": affiliation,
                    },
                )
            counts["contributors"] += 1
        counts["manuscripts"] += 1

    # ── title, abstract, keywords → manuscript_texts ──────────────────────
    rows = bind.execute(
        sa.text(
            "SELECT m.id, m.title, m.abstract, m.keywords, j.primary_language"
            " FROM manuscripts m LEFT JOIN journals j ON j.id = m.journal_id"
            " WHERE (m.title IS NOT NULL OR m.abstract IS NOT NULL OR m.keywords IS NOT NULL)"
            " AND NOT EXISTS (SELECT 1 FROM manuscript_texts t WHERE t.manuscript_id = m.id)"
        )
    ).all()
    insert_text = sa.text(
        "INSERT INTO manuscript_texts (id, manuscript_id, language, title, abstract, keywords)"
        " VALUES (:id, :manuscript_id, :language, :title, :abstract, CAST(:keywords AS jsonb))"
    )
    for manuscript_id, title, abstract, keywords, language in rows:
        words = [
            k.strip()[:100] for k in keywords or [] if isinstance(k, str) and k.strip()
        ]
        bind.execute(
            insert_text,
            {
                "id": uuid.uuid4(),
                "manuscript_id": manuscript_id,
                "language": language or "und",
                "title": _text(title, 500),
                "abstract": abstract,
                "keywords": json.dumps(words) if keywords is not None else None,
            },
        )
        counts["texts"] += 1

    # ── version 1 of a journal manuscript counts as submitted ─────────────
    counts["versions"] = bind.execute(
        sa.text(
            "UPDATE manuscript_versions v SET submitted_at = m.created_at"
            " FROM manuscripts m"
            " WHERE v.manuscript_id = m.id AND v.number = 1"
            " AND m.journal_id IS NOT NULL AND v.submitted_at IS NULL"
        )
    ).rowcount

    print(
        "submissions backfill: {manuscripts} manuscripts with authors → {contributors}"
        " contributors ({skipped} entries without a name skipped, {orcid_dropped} invalid"
        " ORCID iDs dropped); {texts} texts rows; {versions} versions marked submitted".format(
            **counts
        )
    )


def downgrade() -> None:
    pass
