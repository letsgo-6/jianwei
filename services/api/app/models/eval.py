"""评测用例、人工校准标注与质量档案表模型。"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.dataset import utc_now


class EvalCase(Base):
    """由失败会话生成的回归评测用例。"""

    __tablename__ = "eval_cases"
    __table_args__ = (
        UniqueConstraint(
            "job_id",
            "source_conversation_id",
            "input_hash",
            name="uq_eval_cases_job_src_hash",
        ),
        Index("ix_eval_cases_job_created", "job_id", "created_at"),
        Index("ix_eval_cases_job_dedup", "job_id", "dedup_group"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    cluster_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True
    )
    failure_type: Mapped[str] = mapped_column(String(64), nullable=False)
    input: Mapped[str] = mapped_column(Text, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    context: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    rubric: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dedup_group: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class GoldAnnotation(Base):
    """人工仲裁校准标注集（供 eval_labels.py 使用）。"""

    __tablename__ = "gold_annotations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    annotator: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    signals: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    adjudicated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class EvalRun(Base):
    """Prompt 版本与模型质量评测历史档案。"""

    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    label_prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    domain_accuracy: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    domain_f1: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    kappa: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    failure_recall: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    evidence_valid_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
