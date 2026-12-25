"""LLM 调用持久化缓存（SHA-256 键 = model + prompt_version + canonical messages）。"""

import hashlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from app.llm.interfaces import LLMMessage, TokenUsage


def make_cache_key(model: str, prompt_version: str, messages: list[LLMMessage]) -> str:
    """构造稳定缓存键，用于跨任务命中重复对话并降低 3–8% 成本。"""
    canonical = json.dumps(
        [{"role": m.role, "content": m.content} for m in messages],
        sort_keys=True,
        ensure_ascii=False,
    )
    raw = f"{model}\n{prompt_version}\n{canonical}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class LLMCache:
    """内存 + 独立 SQLite 文件持久连接缓存（避免每次 get/set 开关文件并隔离主库事务）。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self._memory: dict[str, tuple[str, int, int]] = {}
        self._db_path = db_path
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                self._db_path,
                timeout=10.0,
                check_same_thread=False,
            )
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_cache (
                    cache_key TEXT PRIMARY KEY,
                    response_text TEXT NOT NULL,
                    tokens_in INTEGER NOT NULL,
                    tokens_out INTEGER NOT NULL
                )
                """
            )
            conn.commit()
            self._conn = conn

    def get(self, key: str) -> tuple[str, TokenUsage] | None:
        """命中返回 (response_text, TokenUsage)，未命中返回 None。"""
        with self._lock:
            hit = self._memory.get(key)
            if hit is not None:
                return hit[0], TokenUsage(tokens_in=hit[1], tokens_out=hit[2])
            if self._conn is None:
                return None
            row = self._conn.execute(
                "SELECT response_text, tokens_in, tokens_out FROM llm_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            self._memory[key] = (row[0], int(row[1]), int(row[2]))
            return row[0], TokenUsage(tokens_in=int(row[1]), tokens_out=int(row[2]))

    def set(self, key: str, response_text: str, usage: TokenUsage) -> None:
        """写入缓存。"""
        with self._lock:
            self._memory[key] = (response_text, usage.tokens_in, usage.tokens_out)
            if self._conn is None:
                return
            self._conn.execute(
                """
                INSERT OR REPLACE INTO llm_cache (cache_key, response_text, tokens_in, tokens_out)
                VALUES (?, ?, ?, ?)
                """,
                (key, response_text, usage.tokens_in, usage.tokens_out),
            )
            self._conn.commit()

    def clear(self) -> None:
        """清空内存与磁盘缓存（仅测试用途）。"""
        with self._lock:
            self._memory.clear()
            if self._conn is not None:
                self._conn.execute("DELETE FROM llm_cache")
                self._conn.commit()

    def close(self) -> None:
        """显式关闭持久 SQLite 缓存连接。"""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"memory_entries": len(self._memory)}
