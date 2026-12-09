"""Temporary passwords, workspace archives, page history and journal activity
(#127, #11, #87, #174; ADR 0034, 0035, 0036)

Revision: 0005_history_and_activity
Previous: 0004_comments_and_ai
Created: 2026-12-09

Squashes the revisions 0005_temporary_passwords to 0008_activity, written before they
reached a production server; `trameo.db.migrate` takes over a database at 0008_activity.

- `users.temporary_password_until`: set when an administrator issues a temporary password.
  While it is set, the account must choose a new password right after signing in; past
  that date, the temporary password no longer signs in.
- `export_jobs.format`: `markdown` (ADR 0029) or `trameo`, the archive that moves a whole
  workspace to another Trameo instance (ADR 0034).
- `doc_updates.author_id`: the account whose connection sent the update (absent: unknown,
  every update stored before this revision, or one written by the server itself). No
  foreign key: the table is append-only, an account deleted later stays named by its id.
- `doc_updates.touched`: for a document with an item map (the root document of a
  workspace, a database), the entries the update changed and their fields. Filled here for
  the updates already stored, by replaying each document once. An update that changed
  nothing (sent again by a device) is marked `{}`: it belongs to nobody's history.
- `attachment_history_refs`: every file a page has ever cited, so that cleanup keeps the
  files of its past versions (ADR 0008).
- `ix_doc_updates_author_id_created_at`: the updates one account sent during a day.
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from pycrdt import Doc, Map
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0005_history_and_activity"
down_revision: str | None = "0004_comments_and_ai"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAGES = "pages"
WHOLE = "*"


def _collect(events: Any, into: dict[str, set[str]]) -> None:
    # Same rule as `trameo.sync.touched.collect`, frozen here with the revision.
    for event in events:
        path = list(getattr(event, "path", ()))
        if not path:
            for key in getattr(event, "keys", {}) or {}:
                into.setdefault(str(key), set()).add(WHOLE)
            continue
        entry = str(path[0])
        if len(path) == 1:
            fields = into.setdefault(entry, set())
            for key in getattr(event, "keys", {}) or {}:
                fields.add(str(key))
        else:
            into.setdefault(entry, set()).add(str(path[1]))


def _observer(found: dict[str, set[str]]) -> Any:
    # One parameter: pycrdt passes the transaction too to a callback that takes two.
    return lambda events: _collect(events, found)


def _noticer(changed: list[bool]) -> Any:
    # A document observer is called only for a transaction that changed something.
    return lambda _event: changed.append(True)


def _backfill(conn: sa.Connection) -> None:
    doc_ids = [row[0] for row in conn.execute(sa.text("SELECT DISTINCT doc_id FROM doc_updates"))]
    record = sa.text("UPDATE doc_updates SET touched = :touched WHERE id = :id").bindparams(
        sa.bindparam("touched", type_=JSONB)
    )
    for doc_id in doc_ids:
        doc: Doc[Any] = Doc()
        found: dict[str, set[str]] = {}
        changed: list[bool] = []
        items = doc.get(PAGES, type=Map)
        items.observe_deep(_observer(found))
        doc.observe(_noticer(changed))
        rows = conn.execute(
            sa.text("SELECT id, data FROM doc_updates WHERE doc_id = :doc ORDER BY id"),
            {"doc": doc_id},
        )
        changes = []
        for update_id, data in rows:
            found.clear()
            changed.clear()
            try:
                doc.apply_update(bytes(data))
            except ValueError:
                continue
            if not changed:
                changes.append({"id": update_id, "touched": {}})
            elif found:
                touched = {entry: sorted(fields) for entry, fields in sorted(found.items())}
                changes.append({"id": update_id, "touched": touched})
        if changes:
            conn.execute(record, changes)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("temporary_password_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "export_jobs",
        sa.Column("format", sa.String(16), nullable=False, server_default="markdown"),
    )

    op.add_column("doc_updates", sa.Column("author_id", sa.Uuid(), nullable=True))
    op.add_column("doc_updates", sa.Column("touched", JSONB(), nullable=True))
    op.create_index("ix_doc_updates_touched", "doc_updates", ["touched"], postgresql_using="gin")
    # The table refuses updates (append-only): allowed for the time of the backfill.
    op.execute("ALTER TABLE doc_updates DISABLE TRIGGER doc_updates_append_only")
    _backfill(op.get_bind())
    op.execute("ALTER TABLE doc_updates ENABLE TRIGGER doc_updates_append_only")

    op.create_table(
        "attachment_history_refs",
        # No foreign key, like `attachment_refs`: a page may cite a file before its upload.
        sa.Column("attachment_id", sa.Uuid(), primary_key=True),
        sa.Column("page_id", sa.Uuid(), primary_key=True),
    )
    op.create_index("ix_attachment_history_refs_page_id", "attachment_history_refs", ["page_id"])
    op.execute(
        "INSERT INTO attachment_history_refs (attachment_id, page_id) "
        "SELECT attachment_id, page_id FROM attachment_refs ON CONFLICT DO NOTHING"
    )

    op.create_index(
        "ix_doc_updates_author_id_created_at", "doc_updates", ["author_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_doc_updates_author_id_created_at", "doc_updates")
    op.drop_index("ix_attachment_history_refs_page_id", "attachment_history_refs")
    op.drop_table("attachment_history_refs")
    op.drop_index("ix_doc_updates_touched", "doc_updates")
    op.drop_column("doc_updates", "touched")
    op.drop_column("doc_updates", "author_id")
    op.drop_column("export_jobs", "format")
    op.drop_column("users", "temporary_password_until")
