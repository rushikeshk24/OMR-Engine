"""Add structured acl_scope JSONB to raw_items/clean_items/decision_candidates & backfill.

Revision ID: 0011_identity_and_acl_capture
Revises: 0010_org_source_connections
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_identity_and_acl_capture"
down_revision: str | None = "0010_org_source_connections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEFAULT_ORG_ACL_JSON = '{"visibility": "org", "person_ids": [], "group_ids": []}'


def upgrade() -> None:
    acl_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    for tbl in ("raw_items", "clean_items", "decision_candidates"):
        with op.batch_alter_table(tbl) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "acl_scope",
                    acl_type,
                    nullable=False,
                    server_default=_DEFAULT_ORG_ACL_JSON,
                )
            )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                "ALTER TABLE raw_items "
                "ALTER COLUMN access_scope TYPE jsonb USING access_scope::jsonb"
            )
        )

    # Backfill existing synthetic/demo rows cleanly with visibility='org'
    backfill_expr = "CAST(:org_acl AS jsonb)" if bind.dialect.name == "postgresql" else ":org_acl"
    for tbl in ("raw_items", "clean_items"):
        op.execute(
            sa.text(
                f"UPDATE {tbl} SET acl_scope = {backfill_expr} WHERE acl_scope IS NULL"
            ).bindparams(org_acl=_DEFAULT_ORG_ACL_JSON)
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                "ALTER TABLE raw_items "
                "ALTER COLUMN access_scope TYPE json USING access_scope::json"
            )
        )

    for tbl in ("decision_candidates", "clean_items", "raw_items"):
        with op.batch_alter_table(tbl) as batch_op:
            batch_op.drop_column("acl_scope")
