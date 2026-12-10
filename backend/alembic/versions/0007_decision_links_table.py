"""Create decision_links table and cluster tracking columns on decisions.

Revision ID: 0007_decision_links
Revises: 0006_decision_candidates
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_decision_links"
down_revision: str | None = "0006_decision_candidates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("decisions", sa.Column("cluster_key", sa.String(128), nullable=True))
    op.add_column("decisions", sa.Column("linker_version", sa.String(32), nullable=True))
    op.add_column(
        "decisions",
        sa.Column("candidate_ids", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "decisions", sa.Column("clean_hash_signature", sa.String(128), nullable=True)
    )
    op.create_index("ix_decisions_cluster_key", "decisions", ["cluster_key"])

    op.create_table(
        "decision_links",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_candidate_id",
            sa.String(64),
            sa.ForeignKey("decision_candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_candidate_id",
            sa.String(64),
            sa.ForeignKey("decision_candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_decision_id",
            sa.String(64),
            sa.ForeignKey("decisions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "target_decision_id",
            sa.String(64),
            sa.ForeignKey("decisions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("relationship_type", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("detection_reason", sa.Text(), nullable=False),
        sa.Column("score_breakdown", sa.JSON(), nullable=False),
        sa.Column("graph_payload", sa.JSON(), nullable=False),
        sa.Column("linker_version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "workspace_id",
            "source_candidate_id",
            "target_candidate_id",
            "relationship_type",
            name="uq_decision_links_ws_pair_type",
        ),
    )
    op.create_index("ix_decision_links_workspace_id", "decision_links", ["workspace_id"])
    op.create_index(
        "ix_decision_links_source_candidate_id",
        "decision_links",
        ["source_candidate_id"],
    )
    op.create_index(
        "ix_decision_links_target_candidate_id",
        "decision_links",
        ["target_candidate_id"],
    )
    op.create_index(
        "ix_decision_links_source_decision_id",
        "decision_links",
        ["source_decision_id"],
    )
    op.create_index(
        "ix_decision_links_target_decision_id",
        "decision_links",
        ["target_decision_id"],
    )
    op.create_index(
        "ix_decision_links_relationship_type",
        "decision_links",
        ["relationship_type"],
    )


def downgrade() -> None:
    op.drop_table("decision_links")
    op.drop_index("ix_decisions_cluster_key", table_name="decisions")
    op.drop_column("decisions", "clean_hash_signature")
    op.drop_column("decisions", "candidate_ids")
    op.drop_column("decisions", "linker_version")
    op.drop_column("decisions", "cluster_key")
