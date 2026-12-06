"""结构自动探测（WildChat / OpenAI messages / 通用表头）与字段映射建议。"""

from dataclasses import dataclass
from typing import Any

from app.ingest.reader import SourceAdapter
from app.schemas.datasets import MappingConfig

_CONV_ID_CANDIDATES = (
    "conversation_hash",
    "conversation_id",
    "session_id",
    "conv_id",
    "dialog_id",
    "thread_id",
    "chat_id",
    "id",
)
_ROLE_CANDIDATES = ("role", "sender", "speaker", "author", "from")
_CONTENT_CANDIDATES = ("content", "text", "message", "utterance", "query", "body")
_TIMESTAMP_CANDIDATES = ("timestamp", "ts", "created_at", "time", "date")
_TURN_CANDIDATES = ("turn", "turn_id", "index", "seq", "step")


@dataclass(slots=True)
class DetectionResult:
    """结构探测产出。"""

    detected_format: str
    confidence: float
    requires_manual: bool
    mapping: MappingConfig
    available_fields: list[str]
    samples: list[dict[str, Any]]


def _find_candidate(fields: list[str], candidates: tuple[str, ...]) -> str | None:
    """按优先级在字段列表中进行大小写不敏感匹配。"""
    lower_map = {f.lower(): f for f in fields}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def _is_message_list(value: Any) -> bool:
    """判断值是否为包含 role/content 的消息字典数组。"""
    if not isinstance(value, list) or len(value) == 0:
        return False
    first_dict = next((item for item in value if isinstance(item, dict)), None)
    if first_dict is None:
        return False
    keys = {str(k).lower() for k in first_dict.keys()}
    has_role = any(k in keys for k in _ROLE_CANDIDATES)
    has_content = any(k in keys for k in _CONTENT_CANDIDATES)
    return has_role and has_content


def _truncate_sample(record: dict[str, Any]) -> dict[str, Any]:
    """裁剪预览样例，防止大字段撑爆建议接口响应。"""
    out: dict[str, Any] = {}
    for k, v in list(record.items())[:12]:
        if isinstance(v, str):
            out[k] = v[:160] + ("..." if len(v) > 160 else "")
        elif isinstance(v, list):
            out[k] = f"[list len={len(v)}]"
        else:
            out[k] = v
    return out


def detect_schema(
    adapter: SourceAdapter,
    source_format: str,
    sample_limit: int = 50,
) -> DetectionResult:
    """抽样前 N 条有效记录，自动识别数据格式与建议字段映射。"""
    valid_records: list[dict[str, Any]] = []
    available_fields: list[str] = []
    seen_fields: set[str] = set()

    for rec in adapter.iter_records():
        if rec.data is None:
            continue
        valid_records.append(rec.data)
        for key in rec.data.keys():
            if key not in seen_fields:
                seen_fields.add(key)
                available_fields.append(key)
        if len(valid_records) >= sample_limit:
            break

    samples = [_truncate_sample(r) for r in valid_records[:3]]

    if not valid_records:
        fallback_mode = "tabular" if source_format == "csv" else "nested"
        return DetectionResult(
            detected_format="unknown",
            confidence=0.0,
            requires_manual=True,
            mapping=MappingConfig(mode=fallback_mode),
            available_fields=available_fields,
            samples=samples,
        )

    # 1. WildChat 探测（conversation 嵌套消息数组）
    wildchat_hits = sum(1 for r in valid_records if _is_message_list(r.get("conversation")))
    if wildchat_hits >= max(1, int(len(valid_records) * 0.5)):
        conv_id = _find_candidate(available_fields, _CONV_ID_CANDIDATES)
        ts_field = _find_candidate(available_fields, _TIMESTAMP_CANDIDATES)
        msg_keys = _collect_nested_keys(valid_records, "conversation")
        return DetectionResult(
            detected_format="wildchat",
            confidence=0.95,
            requires_manual=False,
            mapping=MappingConfig(
                mode="nested",
                messages_field="conversation",
                conversation_id_field=conv_id,
                role_field=_find_candidate(msg_keys, _ROLE_CANDIDATES) or "role",
                content_field=_find_candidate(msg_keys, _CONTENT_CANDIDATES) or "content",
                timestamp_field=ts_field or _find_candidate(msg_keys, _TIMESTAMP_CANDIDATES),
            ),
            available_fields=available_fields,
            samples=samples,
        )

    # 2. OpenAI messages 探测
    openai_hits = sum(1 for r in valid_records if _is_message_list(r.get("messages")))
    if openai_hits >= max(1, int(len(valid_records) * 0.5)):
        conv_id = _find_candidate(available_fields, _CONV_ID_CANDIDATES)
        ts_field = _find_candidate(available_fields, _TIMESTAMP_CANDIDATES)
        msg_keys = _collect_nested_keys(valid_records, "messages")
        return DetectionResult(
            detected_format="openai_messages",
            confidence=0.90,
            requires_manual=False,
            mapping=MappingConfig(
                mode="nested",
                messages_field="messages",
                conversation_id_field=conv_id,
                role_field=_find_candidate(msg_keys, _ROLE_CANDIDATES) or "role",
                content_field=_find_candidate(msg_keys, _CONTENT_CANDIDATES) or "content",
                timestamp_field=ts_field or _find_candidate(msg_keys, _TIMESTAMP_CANDIDATES),
            ),
            available_fields=available_fields,
            samples=samples,
        )

    # 3. 其他嵌套数组字段探测
    for field in available_fields:
        if any(_is_message_list(r.get(field)) for r in valid_records[:10]):
            conv_id = _find_candidate(available_fields, _CONV_ID_CANDIDATES)
            ts_field = _find_candidate(available_fields, _TIMESTAMP_CANDIDATES)
            msg_keys = _collect_nested_keys(valid_records, field)
            return DetectionResult(
                detected_format="nested_generic",
                confidence=0.75,
                requires_manual=False,
                mapping=MappingConfig(
                    mode="nested",
                    messages_field=field,
                    conversation_id_field=conv_id,
                    role_field=_find_candidate(msg_keys, _ROLE_CANDIDATES) or "role",
                    content_field=_find_candidate(msg_keys, _CONTENT_CANDIDATES) or "content",
                    timestamp_field=ts_field or _find_candidate(msg_keys, _TIMESTAMP_CANDIDATES),
                ),
                available_fields=available_fields,
                samples=samples,
            )

    # 4. 扁平/通用表头探测（CSV 或扁平 JSONL）
    conv_id = _find_candidate(available_fields, _CONV_ID_CANDIDATES)
    role_field = _find_candidate(available_fields, _ROLE_CANDIDATES)
    content_field = _find_candidate(available_fields, _CONTENT_CANDIDATES)
    ts_field = _find_candidate(available_fields, _TIMESTAMP_CANDIDATES)
    turn_field = _find_candidate(available_fields, _TURN_CANDIDATES)

    if conv_id and role_field and content_field:
        confidence = 0.85
        detected_format = "tabular"
    elif role_field and content_field:
        confidence = 0.50
        detected_format = "tabular"
    else:
        confidence = 0.20
        detected_format = "unknown"

    return DetectionResult(
        detected_format=detected_format,
        confidence=confidence,
        requires_manual=confidence < 0.6,
        mapping=MappingConfig(
            mode="tabular",
            conversation_id_field=conv_id,
            role_field=role_field or "role",
            content_field=content_field or "content",
            timestamp_field=ts_field,
            turn_field=turn_field,
        ),
        available_fields=available_fields,
        samples=samples,
    )


def _collect_nested_keys(records: list[dict[str, Any]], list_field: str) -> list[str]:
    """收集嵌套消息数组元素中的键名。"""
    keys: list[str] = []
    seen: set[str] = set()
    for rec in records:
        items = rec.get(list_field)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            for k in item.keys():
                if k not in seen:
                    seen.add(k)
                    keys.append(str(k))
    return keys
