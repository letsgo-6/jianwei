"""数据集与会话批量入库仓储层（每 1,000 条批量 INSERT，保证 1 万条 ≤ 30s）。"""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.ingest.mapping import IngestStats, MessageTransformer, ParsedConversation
from app.models.dataset import Conversation, Dataset, Message, RedactionStat


def create_dataset_record(
    db: Session,
    *,
    dataset_id: str,
    name: str,
    source_format: str,
    file_path: str,
    file_size: int,
    mapping: dict[str, Any],
) -> Dataset:
    """插入一条初始数据集记录。"""
    dataset = Dataset(
        id=dataset_id,
        name=name,
        source_format=source_format,
        file_path=file_path,
        file_size=file_size,
        row_total=0,
        row_skipped=0,
        skip_reasons={},
        mapping=mapping,
        sample_mode="full",
        sample_size=None,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return dataset


def get_dataset(db: Session, dataset_id: str) -> Dataset | None:
    """按主键查询数据集。"""
    return db.get(Dataset, dataset_id)


def list_datasets(db: Session) -> list[Dataset]:
    """按创建时间倒序查询全部数据集。"""
    stmt = select(Dataset).order_by(Dataset.created_at.desc())
    return list(db.scalars(stmt).all())


def count_committed_conversations_by_dataset(db: Session) -> dict[str, int]:
    """按数据集聚合已落库会话数量（一次 GROUP BY 查询）。"""
    stmt = select(Conversation.dataset_id, func.count(Conversation.id)).group_by(
        Conversation.dataset_id
    )
    return {dataset_id: int(count) for dataset_id, count in db.execute(stmt).all()}


def update_dataset_mapping(
    db: Session,
    dataset: Dataset,
    *,
    mapping: dict[str, Any],
    row_total: int,
    row_skipped: int,
    skip_reasons: dict[str, int],
) -> Dataset:
    """持久化确认后的字段映射与扫描坏行统计。"""
    dataset.mapping = mapping
    dataset.row_total = row_total
    dataset.row_skipped = row_skipped
    dataset.skip_reasons = skip_reasons
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return dataset


def bulk_commit_conversations(
    db: Session,
    *,
    dataset: Dataset,
    conversations: Iterable[ParsedConversation],
    row_total: int,
    row_skipped: int,
    skip_reasons: dict[str, int],
    sample_mode: str,
    sample_size: int | None,
    message_transformer: MessageTransformer | None = None,
    stats: IngestStats | None = None,
    batch_size: int = 1000,
) -> tuple[int, int]:
    """每 1,000 条批量 INSERT conversations 与 messages；支持重提交幂等覆盖。"""
    # 若该 dataset 曾入库，先清理旧记录保证幂等
    db.execute(delete(Conversation).where(Conversation.dataset_id == dataset.id))

    now = datetime.now(UTC)
    conv_batch: list[dict[str, Any]] = []
    msg_batch: list[dict[str, Any]] = []
    total_convs = 0
    total_msgs = 0

    for conv in conversations:
        conv_id = f"c_{uuid.uuid4().hex[:12]}"
        total_convs += 1

        char_len = 0
        for msg in conv.messages:
            content = message_transformer(msg.content) if message_transformer else msg.content
            char_len += len(content)
            total_msgs += 1
            msg_batch.append(
                {
                    "id": f"m_{uuid.uuid4().hex[:16]}",
                    "conversation_id": conv_id,
                    "role": msg.role,
                    "content": content,
                    "turn": msg.turn,
                    "redacted_at": now,
                    "created_at": now,
                }
            )

        conv_batch.append(
            {
                "id": conv_id,
                "dataset_id": dataset.id,
                "source_id": conv.source_id,
                "started_at": conv.started_at,
                "turn_count": conv.turn_count,
                "char_len": char_len,
                "truncated": False,
                "meta": conv.meta,
                "created_at": now,
            }
        )

        if len(conv_batch) >= batch_size:
            db.execute(insert(Conversation), conv_batch)
            if msg_batch:
                db.execute(insert(Message), msg_batch)
            conv_batch.clear()
            msg_batch.clear()

    if conv_batch:
        db.execute(insert(Conversation), conv_batch)
        if msg_batch:
            db.execute(insert(Message), msg_batch)

    dataset.row_total = stats.row_total if stats is not None else row_total
    dataset.row_skipped = stats.row_skipped if stats is not None else row_skipped
    dataset.skip_reasons = stats.skip_reasons if stats is not None else skip_reasons
    dataset.sample_mode = sample_mode
    dataset.sample_size = sample_size
    db.add(dataset)
    db.commit()
    return total_convs, total_msgs


def replace_redaction_stats(
    db: Session,
    *,
    dataset_id: str,
    hit_counts: dict[str, int],
) -> None:
    """替换指定数据集的脱敏规则命中统计（先删后插保证幂等）。"""
    db.execute(delete(RedactionStat).where(RedactionStat.dataset_id == dataset_id))
    now = datetime.now(UTC)
    rows = [
        {
            "id": f"rs_{uuid.uuid4().hex[:12]}",
            "dataset_id": dataset_id,
            "rule_id": rule_id,
            "hit_count": hit_count,
            "created_at": now,
        }
        for rule_id, hit_count in hit_counts.items()
    ]
    if rows:
        db.execute(insert(RedactionStat), rows)
    db.commit()
