"""字段映射标准化、坏行统计、换行与代码块保留及水塘随机采样。"""

import json
import random
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.ingest.reader import SourceAdapter
from app.schemas.datasets import (
    MappingConfig,
    ParseErrorSample,
    PreviewConversation,
    PreviewMessage,
)

_ROLE_MAP = {
    "user": "user",
    "human": "user",
    "customer": "user",
    "client": "user",
    "用户": "user",
    "客户": "user",
    "assistant": "assistant",
    "gpt": "assistant",
    "bot": "assistant",
    "model": "assistant",
    "ai": "assistant",
    "agent": "assistant",
    "客服": "assistant",
    "助手": "assistant",
    "system": "system",
    "系统": "system",
}


@dataclass(slots=True)
class ParsedMessage:
    """标准化单轮消息。"""

    role: str
    content: str
    turn: int
    timestamp: datetime | None = None


@dataclass(slots=True)
class ParsedConversation:
    """标准化会话对象（完整保留换行与代码块）。"""

    source_id: str
    started_at: datetime | None
    turn_count: int
    char_len: int
    meta: dict[str, Any]
    messages: list[ParsedMessage]


@dataclass(slots=True)
class IngestStats:
    """导入扫描统计累计器。"""

    row_total: int = 0
    valid_conversations: int = 0
    row_skipped: int = 0
    skip_reasons: dict[str, int] = field(default_factory=dict)
    error_samples: list[ParseErrorSample] = field(default_factory=list)
    min_started_at: datetime | None = None
    max_started_at: datetime | None = None

    def record_skip(
        self,
        line: int,
        reason: str,
        snippet: str,
    ) -> None:
        """累计跳过原因并保留前 5 条原文错误片段。"""
        self.row_skipped += 1
        self.skip_reasons[reason] = self.skip_reasons.get(reason, 0) + 1
        if len(self.error_samples) < 5 and reason in (
            "invalid_json",
            "missing_content",
            "empty_conversation",
        ):
            self.error_samples.append(
                ParseErrorSample(
                    line=line,
                    reason=reason,  # type: ignore[arg-type]
                    snippet=snippet[:200],
                )
            )

    def record_timestamp(self, dt: datetime | None) -> None:
        """追踪数据时间跨度。"""
        if dt is None:
            return
        if self.min_started_at is None or dt < self.min_started_at:
            self.min_started_at = dt
        if self.max_started_at is None or dt > self.max_started_at:
            self.max_started_at = dt


def normalize_role(raw_role: Any, aliases: dict[str, str] | None = None) -> str:
    """将原始角色名映射为 user / assistant / system / other。"""
    key = str(raw_role or "").strip()
    if aliases and key in aliases:
        mapped = aliases[key].strip().lower()
        if mapped in ("user", "assistant", "system", "other"):
            return mapped
    return _ROLE_MAP.get(key.lower(), "other")


def parse_timestamp(value: Any) -> datetime | None:
    """宽松解析 ISO 8601、常见日期时间字符串及秒/毫秒时间戳。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None

    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return parse_timestamp(int(text))

    iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _safe_snippet(obj: Any) -> str:
    if isinstance(obj, str):
        return obj[:200]
    try:
        return json.dumps(obj, ensure_ascii=False)[:200]
    except Exception:
        return str(obj)[:200]


def iter_parsed_conversations(
    adapter: SourceAdapter,
    mapping: MappingConfig,
    stats: IngestStats,
) -> Iterator[ParsedConversation]:
    """根据映射配置流式解析为标准化会话，并精确统计坏行与原因。"""
    if mapping.mode == "nested":
        yield from _iter_nested(adapter, mapping, stats)
    else:
        yield from _iter_tabular(adapter, mapping, stats)


def _iter_nested(
    adapter: SourceAdapter,
    mapping: MappingConfig,
    stats: IngestStats,
) -> Iterator[ParsedConversation]:
    msg_field = mapping.messages_field or "conversation"
    for rec in adapter.iter_records():
        stats.row_total += 1
        if rec.error or rec.data is None:
            stats.record_skip(rec.line_no, rec.error or "invalid_json", rec.raw_snippet)
            continue

        row = rec.data
        raw_msgs = row.get(msg_field)
        if not isinstance(raw_msgs, list) or len(raw_msgs) == 0:
            stats.record_skip(rec.line_no, "empty_conversation", _safe_snippet(row))
            continue

        parsed_msgs: list[ParsedMessage] = []
        turn_idx = 0
        for item in raw_msgs:
            if not isinstance(item, dict):
                continue
            raw_content = item.get(mapping.content_field)
            if raw_content is None or str(raw_content).strip() == "":
                continue
            turn_idx += 1
            msg_ts = (
                parse_timestamp(item.get(mapping.timestamp_field))
                if mapping.timestamp_field
                else None
            )
            parsed_msgs.append(
                ParsedMessage(
                    role=normalize_role(item.get(mapping.role_field), mapping.role_aliases),
                    content=str(raw_content),
                    turn=turn_idx,
                    timestamp=msg_ts,
                )
            )

        if not parsed_msgs:
            stats.record_skip(rec.line_no, "missing_content", _safe_snippet(row))
            continue

        conv_id_val = (
            row.get(mapping.conversation_id_field) if mapping.conversation_id_field else None
        )
        source_id = (
            str(conv_id_val).strip()
            if conv_id_val is not None and str(conv_id_val).strip()
            else f"row_{rec.line_no}"
        )

        started_at = (
            parse_timestamp(row.get(mapping.timestamp_field)) if mapping.timestamp_field else None
        )
        if started_at is None:
            started_at = next((m.timestamp for m in parsed_msgs if m.timestamp is not None), None)
        stats.record_timestamp(started_at)

        stats.valid_conversations += 1
        yield ParsedConversation(
            source_id=source_id,
            started_at=started_at,
            turn_count=len(parsed_msgs),
            char_len=sum(len(m.content) for m in parsed_msgs),
            meta={"line_no": rec.line_no},
            messages=parsed_msgs,
        )


def _iter_tabular(
    adapter: SourceAdapter,
    mapping: MappingConfig,
    stats: IngestStats,
) -> Iterator[ParsedConversation]:
    grouped: dict[str, list[tuple[int, int | None, ParsedMessage]]] = {}
    conv_order: list[str] = []

    for rec in adapter.iter_records():
        stats.row_total += 1
        if rec.error or rec.data is None:
            stats.record_skip(rec.line_no, rec.error or "invalid_json", rec.raw_snippet)
            continue

        row = rec.data
        raw_content = row.get(mapping.content_field)
        if raw_content is None or str(raw_content).strip() == "":
            stats.record_skip(rec.line_no, "missing_content", _safe_snippet(row))
            continue

        conv_id_val = (
            row.get(mapping.conversation_id_field) if mapping.conversation_id_field else None
        )
        source_id = (
            str(conv_id_val).strip()
            if conv_id_val is not None and str(conv_id_val).strip()
            else f"row_{rec.line_no}"
        )

        turn_num: int | None = None
        if mapping.turn_field and row.get(mapping.turn_field) not in (None, ""):
            try:
                turn_num = int(row[mapping.turn_field])
            except (TypeError, ValueError):
                turn_num = None

        msg_ts = (
            parse_timestamp(row.get(mapping.timestamp_field))
            if mapping.timestamp_field
            else None
        )
        msg = ParsedMessage(
            role=normalize_role(row.get(mapping.role_field), mapping.role_aliases),
            content=str(raw_content),
            turn=turn_num or 0,
            timestamp=msg_ts,
        )

        if source_id not in grouped:
            grouped[source_id] = []
            conv_order.append(source_id)
        grouped[source_id].append((rec.line_no, turn_num, msg))

    for source_id in conv_order:
        entries = grouped[source_id]
        if any(e[1] is not None for e in entries):
            entries.sort(key=lambda e: (e[1] if e[1] is not None else 10**9, e[0]))

        messages: list[ParsedMessage] = []
        for idx, (_, _, msg) in enumerate(entries, start=1):
            messages.append(
                ParsedMessage(
                    role=msg.role,
                    content=msg.content,
                    turn=idx,
                    timestamp=msg.timestamp,
                )
            )

        started_at = next((m.timestamp for m in messages if m.timestamp is not None), None)
        stats.record_timestamp(started_at)
        stats.valid_conversations += 1
        yield ParsedConversation(
            source_id=source_id,
            started_at=started_at,
            turn_count=len(messages),
            char_len=sum(len(m.content) for m in messages),
            meta={"line_no": entries[0][0]},
            messages=messages,
        )


def reservoir_sample(
    conversations: Iterable[ParsedConversation],
    sample_size: int,
    seed: int = 42,
) -> list[ParsedConversation]:
    """水塘抽样（O(k) 内存），单次遍历均匀抽取 k 条会话。"""
    rng = random.Random(seed)
    reservoir: list[ParsedConversation] = []
    for idx, conv in enumerate(conversations):
        if idx < sample_size:
            reservoir.append(conv)
        else:
            j = rng.randint(0, idx)
            if j < sample_size:
                reservoir[j] = conv
    return reservoir


def to_preview_conversation(conv: ParsedConversation) -> PreviewConversation:
    """转换标准化会话为前端预览 DTO。"""
    return PreviewConversation(
        source_id=conv.source_id,
        started_at=conv.started_at.isoformat() if conv.started_at else None,
        turn_count=conv.turn_count,
        char_len=conv.char_len,
        messages=[
            PreviewMessage(
                role=m.role,
                content=m.content,
                turn=m.turn,
                timestamp=m.timestamp.isoformat() if m.timestamp else None,
            )
            for m in conv.messages
        ],
    )


MessageTransformer = Callable[[str], str]
