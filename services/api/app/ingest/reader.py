"""L1 流式文件读取器与数据源适配器接口（为 P1-3 Langfuse 等外部源预留抽象）。"""

import csv
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Protocol

import ijson

from app.core.errors import AppError

MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # 200MB
SUPPORTED_FORMATS = {"json", "jsonl", "csv"}
_JSON_WRAPPER_KEYS = ("data", "items", "conversations", "records")

# 提高 CSV 单字段上限，避免长对话触发 field larger than field limit
csv.field_size_limit(10 * 1024 * 1024)


@dataclass(slots=True)
class RawRecord:
    """流式读取产出的单条原始记录（或解析错误记录）。"""

    line_no: int
    data: dict[str, Any] | None
    error: str | None = None
    raw_snippet: str = ""


class SourceAdapter(Protocol):
    """数据源读取协议：MVP 使用文件流，P1-3 Langfuse 等可无缝实现同一协议。"""

    def iter_records(self) -> Iterator[RawRecord]:
        """按条产出原始记录，不整体加载进内存。"""
        ...


def detect_source_format_by_name(filename: str) -> str:
    """根据文件名后缀识别格式，不支持时抛出 AppError。"""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in SUPPORTED_FORMATS:
        raise AppError(
            code="E_UNSUPPORTED_FORMAT",
            message=f"不支持的文件格式：.{ext or 'unknown'}，仅支持 JSON / JSONL / CSV",
            status_code=400,
            details={"filename": filename, "supported": sorted(SUPPORTED_FORMATS)},
        )
    return ext


def save_upload_stream(
    source_stream: BinaryIO,
    target_path: Path,
    max_bytes: int = MAX_UPLOAD_BYTES,
    chunk_size: int = 1024 * 1024,
) -> int:
    """分块流式将上传文件落盘，超过 200MB 立即中断并清理临时文件。"""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    try:
        with target_path.open("wb") as out:
            while True:
                chunk = source_stream.read(chunk_size)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise AppError(
                        code="E_FILE_TOO_LARGE",
                        message="上传文件超过 200MB 上限",
                        status_code=413,
                        details={"max_bytes": max_bytes},
                    )
                out.write(chunk)
    except Exception:
        target_path.unlink(missing_ok=True)
        raise

    if total_bytes == 0:
        target_path.unlink(missing_ok=True)
        raise AppError(
            code="E_EMPTY_FILE",
            message="上传文件为空",
            status_code=400,
        )
    return total_bytes


def _detect_json_stream_prefix(file_path: Path) -> str | None:
    """探测 JSON 顶层结构对应的 ijson 前缀：顶层数组返回 'item'，常见包装键返回 'key.item'。"""
    with file_path.open("rb") as fb:
        # 读取首个非空白字符判断是数组还是对象
        first_char = b""
        while True:
            ch = fb.read(1)
            if not ch:
                return None
            if not ch.isspace():
                first_char = ch
                break

        if first_char == b"[":
            return "item"
        if first_char != b"{":
            return None

        fb.seek(0)
        try:
            for prefix, event, value in ijson.parse(fb):
                if prefix == "" and event == "map_key" and value in _JSON_WRAPPER_KEYS:
                    return f"{value}.item"
                # 只探测顶层首层 key，避免扫描整个大文件
                if prefix.count(".") >= 1:
                    break
        except Exception:
            return None
    return None


class FileSourceAdapter:
    """本地 JSON / JSONL / CSV 流式读取器。"""

    def __init__(self, file_path: Path, source_format: str) -> None:
        self.file_path = file_path
        self.source_format = source_format.lower()

    def iter_records(self) -> Iterator[RawRecord]:
        if self.source_format == "jsonl":
            yield from self._iter_jsonl()
        elif self.source_format == "json":
            yield from self._iter_json()
        elif self.source_format == "csv":
            yield from self._iter_csv()
        else:
            raise AppError(
                code="E_UNSUPPORTED_FORMAT",
                message=f"不支持的格式：{self.source_format}",
                status_code=400,
            )

    def _iter_jsonl(self) -> Iterator[RawRecord]:
        with self.file_path.open("r", encoding="utf-8-sig", errors="replace") as f:
            for line_no, raw_line in enumerate(f, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError:
                    yield RawRecord(
                        line_no=line_no,
                        data=None,
                        error="invalid_json",
                        raw_snippet=stripped[:200],
                    )
                    continue
                if not isinstance(obj, dict):
                    yield RawRecord(
                        line_no=line_no,
                        data=None,
                        error="invalid_json",
                        raw_snippet=stripped[:200],
                    )
                    continue
                yield RawRecord(line_no=line_no, data=obj)

    def _iter_json(self) -> Iterator[RawRecord]:
        prefix = _detect_json_stream_prefix(self.file_path)
        if prefix is None:
            # 兜底尝试按单个 JSON 对象解析（仅小片段失败则返回 invalid_json）
            with self.file_path.open("rb") as fb:
                try:
                    raw = json.load(fb)
                except Exception:
                    snippet = self.file_path.read_text(
                        encoding="utf-8", errors="replace"
                    )[:200]
                    yield RawRecord(
                        line_no=1,
                        data=None,
                        error="invalid_json",
                        raw_snippet=snippet,
                    )
                    return
                if isinstance(raw, dict):
                    yield RawRecord(line_no=1, data=raw)
                elif isinstance(raw, list):
                    for idx, item in enumerate(raw, start=1):
                        if isinstance(item, dict):
                            yield RawRecord(line_no=idx, data=item)
                        else:
                            yield RawRecord(
                                line_no=idx,
                                data=None,
                                error="invalid_json",
                                raw_snippet=str(item)[:200],
                            )
                return

        with self.file_path.open("rb") as fb:
            idx = 0
            try:
                for item in ijson.items(fb, prefix):
                    idx += 1
                    if isinstance(item, dict):
                        yield RawRecord(line_no=idx, data=item)
                    else:
                        yield RawRecord(
                            line_no=idx,
                            data=None,
                            error="invalid_json",
                            raw_snippet=str(item)[:200],
                        )
            except Exception:
                snippet = self.file_path.read_text(encoding="utf-8", errors="replace")[:200]
                yield RawRecord(
                    line_no=idx + 1,
                    data=None,
                    error="invalid_json",
                    raw_snippet=snippet,
                )

    def _iter_csv(self) -> Iterator[RawRecord]:
        with self.file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                return
            for line_no, row in enumerate(reader, start=2):
                # 忽略全空行
                if not any(v is not None and str(v).strip() != "" for v in row.values()):
                    continue
                cleaned = {str(k): (v if v is not None else "") for k, v in row.items() if k}
                yield RawRecord(line_no=line_no, data=cleaned)
