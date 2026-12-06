"""结构自动探测单元测试：WildChat / OpenAI messages / CSV / 低置信度强走手动。"""

import json
from pathlib import Path

from app.ingest.detectors import detect_schema
from app.ingest.reader import FileSourceAdapter


def test_detect_wildchat_zero_manual_mapping(tmp_path: Path) -> None:
    sample = tmp_path / "wildchat.jsonl"
    rows = [
        {
            "conversation_hash": f"wc_{i}",
            "timestamp": "2026-11-01T10:00:00Z",
            "conversation": [
                {"role": "user", "content": "你好"},
                {"role": "assistant", "content": "请问有什么可以帮您？"},
            ],
        }
        for i in range(5)
    ]
    sample.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")

    result = detect_schema(FileSourceAdapter(sample, "jsonl"), "jsonl")
    assert result.detected_format == "wildchat"
    assert result.confidence >= 0.9
    assert result.requires_manual is False
    assert result.mapping.mode == "nested"
    assert result.mapping.messages_field == "conversation"
    assert result.mapping.conversation_id_field == "conversation_hash"


def test_detect_openai_messages_json(tmp_path: Path) -> None:
    sample = tmp_path / "openai.json"
    rows = [
        {
            "id": "conv_1",
            "created_at": "2026-11-01T12:00:00Z",
            "messages": [
                {"role": "user", "content": "写个快排"},
                {"role": "assistant", "content": "def qsort(a): ..."},
            ],
        }
    ]
    sample.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    result = detect_schema(FileSourceAdapter(sample, "json"), "json")
    assert result.detected_format == "openai_messages"
    assert result.requires_manual is False
    assert result.mapping.messages_field == "messages"
    assert result.mapping.conversation_id_field == "id"


def test_detect_csv_tabular_and_low_confidence_manual(tmp_path: Path) -> None:
    good_csv = tmp_path / "good.csv"
    good_csv.write_text(
        "session_id,role,text,ts\ns1,user,退款进度,2026-11-01 10:00:00\n",
        encoding="utf-8",
    )
    good_res = detect_schema(FileSourceAdapter(good_csv, "csv"), "csv")
    assert good_res.detected_format == "tabular"
    assert good_res.confidence >= 0.8
    assert good_res.requires_manual is False
    assert good_res.mapping.conversation_id_field == "session_id"
    assert good_res.mapping.content_field == "text"

    ambiguous_csv = tmp_path / "ambiguous.csv"
    ambiguous_csv.write_text("col_a,col_b,col_c\n1,2,3\n", encoding="utf-8")
    bad_res = detect_schema(FileSourceAdapter(ambiguous_csv, "csv"), "csv")
    assert bad_res.confidence < 0.6
    assert bad_res.requires_manual is True
