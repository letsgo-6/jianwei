"""向量、聚类、物化统计、人工叠加修正与机会卡片表模型。"""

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
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.dataset import utc_now


class Embedding(Base):
    """按文本哈希去重复用的向量缓存表。"""

    __tablename__ = "embeddings"
    __table_args__ = (UniqueConstraint("text_hash", "model", name="uq_embeddings_hash_model"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class Cluster(Base):
    """两层意图聚类簇定义表（机器产出，不可变）。"""

    __tablename__ = "clusters"
    __table_args__ = (Index("ix_clusters_job_level", "job_id", "level"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True
    )
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class ClusterMember(Base):
    """簇与会话的隶属关系表。"""

    __tablename__ = "cluster_members"
    __table_args__ = (
        Index("ix_cluster_members_job_cluster", "job_id", "cluster_id"),
        Index("ix_cluster_members_job_conv", "job_id", "conversation_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    cluster_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    membership_prob: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    is_outlier: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ClusterStat(Base):
    """物化聚合统计表，洞察看板只读此表。"""

    __tablename__ = "cluster_stats"
    __table_args__ = (
        UniqueConstraint("job_id", "cluster_id", name="uq_cluster_stats_job_cluster"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    cluster_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False
    )
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    share: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    success_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    partial_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    failure_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    unknown_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    dsat_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    signal_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    failure_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    sample_conversation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    value_weight: Mapped[float] = mapped_column(Float, nullable=False, default=3.0)


class ClusterOverride(Base):
    """人工对聚类结果的重命名/合并/移动/排除叠加层。"""

    __tablename__ = "cluster_overrides"
    __table_args__ = (Index("ix_cluster_overrides_job_created", "job_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_cluster_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True
    )
    target_cluster_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class Opportunity(Base):
    """机会分排序与改进建议卡片表。"""

    __tablename__ = "opportunities"
    __table_args__ = (Index("ix_opportunities_job_rank", "job_id", "rank"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    cluster_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    evidence_conversation_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    components: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    ignore_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    card_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
