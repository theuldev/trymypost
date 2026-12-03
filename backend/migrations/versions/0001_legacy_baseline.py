"""Record the existing conditional schema upgrades as a versioned baseline.

Revision ID: 0001_legacy_baseline
Revises:
Create Date: 2026-10-31
"""

from typing import Sequence, Union

from alembic import op

from trymypost_ai.infrastructure.db.session import upgrade_legacy_schema


revision: str = "0001_legacy_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.run_async(upgrade_legacy_schema)


def downgrade() -> None:
    # This baseline adopts and labels the existing schema. Removing the marker
    # must never drop user tables or their contents.
    pass
