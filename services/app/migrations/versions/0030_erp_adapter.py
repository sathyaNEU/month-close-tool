"""The ERP adapter (Stage 16c-1, ADR-0042).

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-10

- **A journal the ERP rejected** after the GL took it is ``erp_rejected``, with the ERP's message and when. It is
  corrected through a reversal and a new journal; the ledger keeps what it posted. A reversal of a rejected journal is
  never sent to the ERP, which never took the original (``erp_skip``).
- **The ERP's answers on a journal:** its document's link beside its id; the reason the ERP's check last refused it,
  and when, which a posting run leaves it approved for; and when it was sent to the ERP (``erp_sent_at``), which the
  scheduler's task claims it by.
- **Every answer kept:** ``erp_postings`` records each call's answer for each journal and revision (a check, a post or
  a reversal; accepted, refused, rejected or failed), with the ERP's code, message, document and link. Insert-only for
  the app.
"""

from __future__ import annotations

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

STATUSES = (
    "draft", "pending_approval", "approved", "posting", "posted", "erp_confirmed", "erp_rejected", "cancelled",
)  # fmt: skip


def _status_check(statuses: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{s}'" for s in statuses)
    return f"ALTER TABLE journals ADD CONSTRAINT journals_status_check CHECK (status IN ({listed}))"


UPGRADE = [
    "ALTER TABLE journals DROP CONSTRAINT journals_status_check",
    _status_check(STATUSES),
    """
    ALTER TABLE journals
      ADD COLUMN erp_document_url text CHECK (length(erp_document_url) BETWEEN 1 AND 2000),
      ADD COLUMN erp_message text CHECK (length(erp_message) BETWEEN 1 AND 2000),
      ADD COLUMN erp_rejected_at timestamptz,
      ADD COLUMN erp_check_reason text CHECK (length(erp_check_reason) BETWEEN 1 AND 2000),
      ADD COLUMN erp_checked_at timestamptz,
      ADD COLUMN erp_sent_at timestamptz,
      ADD COLUMN erp_skip boolean NOT NULL DEFAULT false""",
    "ALTER TABLE journals DROP CONSTRAINT journals_posted_has_time",
    "ALTER TABLE journals ADD CONSTRAINT journals_posted_has_time CHECK (status NOT IN ('posted', 'erp_confirmed', "
    "'erp_rejected') OR (posted_at IS NOT NULL AND posting_run_id IS NOT NULL))",
    "ALTER TABLE journals ADD CONSTRAINT journals_rejected_has_message "
    "CHECK (status <> 'erp_rejected' OR (erp_message IS NOT NULL AND erp_rejected_at IS NOT NULL))",
    "CREATE INDEX journals_to_erp ON journals (posted_at, journal_id) WHERE status = 'posted' AND NOT erp_skip",
    """
    CREATE TABLE erp_postings (
      posting_id   uuid PRIMARY KEY,
      journal_id   uuid NOT NULL REFERENCES journals (journal_id),
      revision     integer NOT NULL CHECK (revision >= 1),
      call         text NOT NULL CHECK (call IN ('check', 'post', 'reverse')),
      adapter      text NOT NULL CHECK (length(adapter) BETWEEN 1 AND 40),
      outcome      text NOT NULL CHECK (outcome IN ('accepted', 'refused', 'rejected', 'failed')),
      code         text CHECK (length(code) BETWEEN 1 AND 100),
      message      text CHECK (length(message) BETWEEN 1 AND 2000),
      document_id  text CHECK (length(document_id) BETWEEN 1 AND 50),
      url          text CHECK (length(url) BETWEEN 1 AND 2000),
      requested_by text NOT NULL,
      at           timestamptz NOT NULL DEFAULT clock_timestamp(),
      CHECK (outcome <> 'accepted' OR call = 'check' OR document_id IS NOT NULL)
    )""",
    "CREATE INDEX erp_postings_by_journal ON erp_postings (journal_id, at)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON erp_postings FROM close_app",
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM journals WHERE status = 'erp_rejected' OR erp_skip)
         OR EXISTS (SELECT 1 FROM erp_postings) THEN
        RAISE EXCEPTION 'the ERP has answered: the downgrade would lose its rejections and its answers';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS erp_postings",
    "DROP INDEX IF EXISTS journals_to_erp",
    "ALTER TABLE journals DROP CONSTRAINT IF EXISTS journals_rejected_has_message",
    "ALTER TABLE journals DROP CONSTRAINT journals_posted_has_time",
    "ALTER TABLE journals ADD CONSTRAINT journals_posted_has_time "
    "CHECK (status NOT IN ('posted', 'erp_confirmed') OR (posted_at IS NOT NULL AND posting_run_id IS NOT NULL))",
    """
    ALTER TABLE journals
      DROP COLUMN IF EXISTS erp_skip,
      DROP COLUMN IF EXISTS erp_sent_at,
      DROP COLUMN IF EXISTS erp_checked_at,
      DROP COLUMN IF EXISTS erp_check_reason,
      DROP COLUMN IF EXISTS erp_rejected_at,
      DROP COLUMN IF EXISTS erp_message,
      DROP COLUMN IF EXISTS erp_document_url""",
    "ALTER TABLE journals DROP CONSTRAINT journals_status_check",
    _status_check(tuple(s for s in STATUSES if s != "erp_rejected")),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
