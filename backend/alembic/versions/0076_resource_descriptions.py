"""Store usage descriptions for external resources."""

from alembic import op

from mnemonic_api.external_resource_db import description_column

revision = "0076_resource_descriptions"
down_revision = "0075_progress_body_limit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("external_resources", description_column())


def downgrade() -> None:
    op.drop_column("external_resources", "description")
