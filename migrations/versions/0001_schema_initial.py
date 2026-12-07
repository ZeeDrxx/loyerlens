"""Schéma initial : users, estimations, feedback

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("consent_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_table(
        "estimations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("model_version", sa.String(20), nullable=False),
        sa.Column("zone", sa.String(120), nullable=False),
        sa.Column("state", sa.String(2), nullable=False),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("loyer_estime", sa.Float(), nullable=False),
        sa.Column("borne_basse", sa.Float(), nullable=False),
        sa.Column("borne_haute", sa.Float(), nullable=False),
        sa.Column("fiabilite", sa.String(20), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False),
    )
    for col in ["user_id", "created_at", "model_version", "zone", "state"]:
        op.create_index(f"ix_estimations_{col}", "estimations", [col])
    op.create_table(
        "feedback",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("estimation_id", sa.String(36), sa.ForeignKey("estimations.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("loyer_reel", sa.Float(), nullable=False),
        sa.Column("commentaire", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table("feedback")
    op.drop_table("estimations")
    op.drop_table("users")
