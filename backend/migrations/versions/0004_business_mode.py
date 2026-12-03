"""Add isolated company, video, kit and Gemini configuration stores."""
from alembic import op
from trymypost_ai.infrastructure.db.models.business import CompanyProfile, BusinessVideo, VideoKit, VideoSettings

revision = "0004_business_mode"
down_revision = "0003_gmail_delivery"
branch_labels = None
depends_on = None


def upgrade():
    for model in (CompanyProfile, BusinessVideo, VideoKit, VideoSettings):
        model.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Preserve business history on downgrade, as with the existing migrations.
    pass
