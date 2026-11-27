"""outbox published_at index"""

from alembic import op

revision = "0003"
down_revision = "0001"


def upgrade() -> None:
    op.create_index("ix_outbox_published_at", "outbox", ["published_at"])


def downgrade() -> None:
    op.drop_index("ix_outbox_published_at", table_name="outbox")
