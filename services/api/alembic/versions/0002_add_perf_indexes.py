"""补充高频查询复合索引：jobs(dataset_id)、cluster_members(job_id, conversation_id) 等。"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_add_perf_indexes"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_jobs_dataset_id", "jobs", ["dataset_id"])
    op.create_index(
        "ix_cluster_members_job_conv", "cluster_members", ["job_id", "conversation_id"]
    )
    op.create_index("ix_labels_job_outcome", "labels", ["job_id", "outcome"])
    op.create_index("ix_eval_cases_job_created", "eval_cases", ["job_id", "created_at"])
    op.create_index("ix_eval_cases_job_dedup", "eval_cases", ["job_id", "dedup_group"])


def downgrade() -> None:
    op.drop_index("ix_eval_cases_job_dedup", table_name="eval_cases")
    op.drop_index("ix_eval_cases_job_created", table_name="eval_cases")
    op.drop_index("ix_labels_job_outcome", table_name="labels")
    op.drop_index("ix_cluster_members_job_conv", table_name="cluster_members")
    op.drop_index("ix_jobs_dataset_id", table_name="jobs")
