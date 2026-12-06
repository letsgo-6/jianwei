"""坏行统计（100 行坏数据）、换行代码块保留与水塘随机采样单元测试。"""

import json
from pathlib import Path

from app.ingest.mapping import (
    IngestStats,
    iter_parsed_conversations,
    reservoir_sample,
)
from app.ingest.reader import FileSourceAdapter
from app.schemas.datasets import MappingConfig


def test_100_bad_rows_skip_reasons_and_preserve_codeblocks(tmp_path: Path) -> None:
    path = tmp_path / "mixed.jsonl"
    lines: list[str] = []

    # 10 条正常多轮会话（含换行与代码块）
    for i in range(10):
        lines.append(
            json.dumps(
                {
                    "conversation_hash": f"ok_{i}",
                    "timestamp": "2026-11-01T10:00:00Z",
                    "conversation": [
                        {"role": "user", "content": f"第{i}条\n问题"},
                        {
                            "role": "assistant",
                            "content": "示例：\n```python\nprint('hello')\n```",
                        },
                    ],
                },
                ensure_ascii=False,
            )
        )

    # 40 行 invalid_json
    for i in range(40):
        lines.append(f"{{bad_json_{i}")
    # 30 行 empty_conversation
    for i in range(30):
        lines.append(json.dumps({"conversation_hash": f"empty_{i}", "conversation": []}))
    # 30 行 missing_content
    for i in range(30):
        lines.append(
            json.dumps(
                {
                    "conversation_hash": f"nocontent_{i}",
                    "conversation": [{"role": "user", "content": "   "}],
                }
            )
        )

    path.write_text("\n".join(lines), encoding="utf-8")
    adapter = FileSourceAdapter(path, "jsonl")
    mapping = MappingConfig(
        mode="nested",
        messages_field="conversation",
        conversation_id_field="conversation_hash",
        role_field="role",
        content_field="content",
        timestamp_field="timestamp",
    )
    stats = IngestStats()
    convs = list(iter_parsed_conversations(adapter, mapping, stats))

    assert len(convs) == 10
    assert stats.row_total == 110
    assert stats.row_skipped == 100
    assert stats.skip_reasons == {
        "invalid_json": 40,
        "empty_conversation": 30,
        "missing_content": 30,
    }
    assert len(stats.error_samples) == 5
    assert "```python\nprint('hello')\n```" in convs[0].messages[1].content
    assert "\n问题" in convs[0].messages[0].content


def test_reservoir_sample_exact_count(tmp_path: Path) -> None:
    path = tmp_path / "sample.jsonl"
    rows = [
        json.dumps(
            {
                "id": f"c_{i}",
                "messages": [{"role": "user", "content": f"内容 {i}"}],
            },
            ensure_ascii=False,
        )
        for i in range(100)
    ]
    path.write_text("\n".join(rows), encoding="utf-8")

    adapter = FileSourceAdapter(path, "jsonl")
    mapping = MappingConfig(
        mode="nested",
        messages_field="messages",
        conversation_id_field="id",
    )
    stats = IngestStats()
    sampled = reservoir_sample(iter_parsed_conversations(adapter, mapping, stats), 25, seed=7)
    assert len(sampled) == 25
    assert len({c.source_id for c in sampled}) == 25
