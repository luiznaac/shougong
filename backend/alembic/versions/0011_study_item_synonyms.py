"""study item synonyms

Revision ID: 0011_study_item_synonyms
Revises: 0010_hanzihero_connection
Create Date: 2026-12-02 00:00:00.000000

Adds the learner-authored synonym list to `study_item`: an ordered JSON array of
free-text glosses, empty by default. Existing rows backfill to an empty array.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011_study_item_synonyms"
down_revision: str | Sequence[str] | None = "0010_hanzihero_connection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "study_item",
        sa.Column("synonyms", sa.JSON(), nullable=False, server_default=sa.text("(JSON_ARRAY())")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("study_item", "synonyms")
