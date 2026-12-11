"""Create forecast utility runs, scores and experiments."""

from alembic import op
import sqlalchemy as sa


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'prediction_runs',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('as_of', sa.Date, nullable=False),
        sa.Column('region', sa.String(12), nullable=False),
        sa.Column('family', sa.String(24), nullable=False),
        sa.Column('horizon_days', sa.Integer, nullable=False),
        sa.Column('model', sa.String(24), nullable=False),
        sa.Column('model_version', sa.String(64), nullable=False),
        sa.Column('gain_threshold_pct', sa.Float, nullable=False),
        sa.Column('observations_used', sa.Integer, nullable=False),
    )
    op.create_table(
        'prediction_scores',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('run_id', sa.Integer, sa.ForeignKey('prediction_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('corpus', sa.String(24), nullable=False),
        sa.Column('probability', sa.Float),
        sa.Column('rank', sa.Integer),
        sa.Column('documents_used', sa.Integer, nullable=False),
        sa.Column('topics', sa.String(128), nullable=False),
    )
    op.create_index('ix_prediction_scores_run_id', 'prediction_scores', ['run_id'])
    op.create_table(
        'experiments',
        sa.Column('id', sa.String(48), primary_key=True),
        sa.Column('model', sa.String(24), nullable=False),
        sa.Column('feature_set', sa.String(32), nullable=False),
        sa.Column('dataset_version', sa.String(64), nullable=False),
        sa.Column('parameter', sa.String(24)),
        sa.Column('value', sa.Float),
        sa.Column('validation_brier', sa.Float, nullable=False),
        sa.Column('validation_ap', sa.Float, nullable=False),
        sa.Column('test_brier', sa.Float, nullable=False),
        sa.Column('test_ap', sa.Float, nullable=False),
    )


def downgrade():
    op.drop_table('experiments')
    op.drop_index('ix_prediction_scores_run_id', table_name='prediction_scores')
    op.drop_table('prediction_scores')
    op.drop_table('prediction_runs')
