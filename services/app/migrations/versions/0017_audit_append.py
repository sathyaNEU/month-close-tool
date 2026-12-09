"""The audit chain appended by one database function (Stage 12a).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09

Every audited commit takes the chain's head, the one lock all of them share, just before it commits. The app read the
head, read the time, hashed in Python, inserted the events and moved the head: five round trips under the lock.
``audit_append(events)`` does all of it in one statement, with Postgres's own SHA-256, so the lock is held for that
statement and the commit.

The app sends each event's record in RFC 8785 JSON, in three pieces around the two values only the head gives (the
time, read after the lock, and the position); the function joins them and hashes, so its hashes are those the Python
verifier recomputes. The function runs as its owner, and the app may no longer insert events or move the head itself:
the chain grows only through the function.
"""

from __future__ import annotations

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

APPEND = """
CREATE FUNCTION audit_append(events jsonb) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = close, pg_temp AS $$
DECLARE
  next_seq bigint;
  prev bytea;
  stamped_at timestamptz;
  stamp text;
  e jsonb;
  hashed bytea;
BEGIN
  SELECT last_seq, last_hash INTO next_seq, prev FROM audit_chain_head WHERE id = 1 FOR UPDATE;
  stamped_at := clock_timestamp();
  stamp := to_char(stamped_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
  FOR e IN SELECT t.value FROM jsonb_array_elements(events) WITH ORDINALITY AS t (value, n) ORDER BY t.n LOOP
    next_seq := next_seq + 1;
    hashed := sha256(prev || convert_to(
      (e ->> 'before_time') || stamp || (e ->> 'before_seq') || next_seq::text || (e ->> 'after_seq'), 'UTF8'
    ));
    INSERT INTO audit_events
      (seq, recorded_at, actor, action, outcome, entity_ids, target, request_id, payload, prev_hash, hash)
    VALUES (
      next_seq, stamped_at, e ->> 'actor', e ->> 'action', e ->> 'outcome',
      ARRAY(SELECT x.v FROM jsonb_array_elements_text(e -> 'entity_ids') WITH ORDINALITY AS x (v, n) ORDER BY x.n),
      e ->> 'target', e ->> 'request_id', e -> 'payload', prev, hashed
    );
    prev := hashed;
  END LOOP;
  UPDATE audit_chain_head SET last_seq = next_seq, last_hash = prev WHERE id = 1;
  RETURN next_seq;
END
$$"""


def upgrade() -> None:
    op.execute(APPEND)
    op.execute("REVOKE ALL ON FUNCTION audit_append(jsonb) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION audit_append(jsonb) TO close_app")
    op.execute("REVOKE INSERT ON audit_events FROM close_app")
    op.execute("REVOKE UPDATE ON audit_chain_head FROM close_app")


def downgrade() -> None:
    op.execute("GRANT INSERT ON audit_events TO close_app")
    op.execute("GRANT UPDATE ON audit_chain_head TO close_app")
    op.execute("DROP FUNCTION IF EXISTS audit_append(jsonb)")
