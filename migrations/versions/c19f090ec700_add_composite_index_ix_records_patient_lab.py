"""add composite index ix_records_patient_lab

Revision ID: c19f090ec700
Revises: badbed1b735d
Create Date: 2026-06-27 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c19f090ec700'
down_revision = 'badbed1b735d'
branch_labels = None
depends_on = None


def upgrade():
    # Composite index accelerates "records for this patient from this lab"
    # queries (e.g. lab dashboard uploads-by-patient views).
    op.create_index(
        'ix_records_patient_lab',
        'medical_records',
        ['patient_id', 'laboratory_id'],
        unique=False,
    )


def downgrade():
    op.drop_index('ix_records_patient_lab', table_name='medical_records')
