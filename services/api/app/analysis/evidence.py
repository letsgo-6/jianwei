"""证据子串校验与原文字符偏移定位（支持空白与全半角标点归一化映射）。"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


class EvidenceMessageLike(Protocol):
    """定位证据所需的最小消息字段协议。"""

    id: str
    content: str
    turn: int


@dataclass(frozen=True, slots=True)
class EvidenceLocation:
    """证据在原始消息中的精确字符偏移定位结果。"""

    valid: bool
    message_id: str | None
    start: int | None
    end: int | None


_PUNCT_TRANSLATE = {
    "，": ",",
    "。": ".",
    "！": "!",
    "？": "?",
    "：": ":",
    "；": ";",
    "（": "(",
    "）": ")",
    "“": '"',
    "”": '"',
    "‘": "'",
    "’": "'",
    "　": " ",
}


_PUNCT_CHARS = frozenset(",.!?:;()\"'")


def _normalize_with_index_map(text: str) -> tuple[str, list[int]]:
    """归一化空白与常见全半角标点（消除标点相邻空白差异），并记录每个归一化字符的原串下标。"""
    norm_chars: list[str] = []
    idx_map: list[int] = []
    pending_space_idx: int | None = None

    for idx, ch in enumerate(text):
        mapped = _PUNCT_TRANSLATE.get(ch, ch)
        if mapped.isspace():
            if norm_chars and norm_chars[-1] not in _PUNCT_CHARS and pending_space_idx is None:
                pending_space_idx = idx
            continue

        lowered = mapped.lower()
        if (
            lowered not in _PUNCT_CHARS
            and pending_space_idx is not None
            and norm_chars
            and norm_chars[-1] not in _PUNCT_CHARS
        ):
            norm_chars.append(" ")
            idx_map.append(pending_space_idx)
        pending_space_idx = None

        norm_chars.append(lowered)
        idx_map.append(idx)

    return "".join(norm_chars), idx_map


def locate_evidence(messages: Sequence[EvidenceMessageLike], quote: str) -> EvidenceLocation:
    """在消息列表中定位 quote 的字符区间；无法匹配时返回 valid=False。"""
    cleaned = (quote or "").strip()
    if len(cleaned) < 2:
        return EvidenceLocation(valid=False, message_id=None, start=None, end=None)

    ordered = sorted(messages, key=lambda m: m.turn)

    # 1. 精确子串匹配（优先匹配靠后的轮次，通常失败证据出现在关键交互轮）
    for msg in reversed(ordered):
        pos = msg.content.find(cleaned)
        if pos != -1:
            return EvidenceLocation(
                valid=True,
                message_id=msg.id,
                start=pos,
                end=pos + len(cleaned),
            )

    # 2. 归一化空白/全半角标点后匹配，并映射回原消息精确起止偏移
    norm_quote, _ = _normalize_with_index_map(cleaned)
    if len(norm_quote) < 2:
        return EvidenceLocation(valid=False, message_id=None, start=None, end=None)

    for msg in reversed(ordered):
        norm_content, idx_map = _normalize_with_index_map(msg.content)
        pos = norm_content.find(norm_quote)
        if pos != -1:
            orig_start = idx_map[pos]
            orig_end = idx_map[pos + len(norm_quote) - 1] + 1
            return EvidenceLocation(
                valid=True,
                message_id=msg.id,
                start=orig_start,
                end=orig_end,
            )

    return EvidenceLocation(valid=False, message_id=None, start=None, end=None)
