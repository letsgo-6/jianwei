"""向量化与按文本哈希跨任务复用缓存（B4）。

支持两种后端：
1. `BAAI/bge-m3`（可选安装 sentence-transformers 时启用，batch_size=32）；
2. `DeterministicNgramBackend`（local-ngram-256）：基于确定性特征哈希与中文 n-gram 投影，
   无需外网下载 2GB+ 模型权重即可在本地与 CI 稳定复现，且向量写入同一 embeddings 表。
"""

import hashlib
import importlib.util
import math
import re
import uuid
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models.analysis import Embedding
from app.schemas.privacy import ClusteringConfig


class EmbeddingBackend(Protocol):
    """文本向量化后端协议。"""

    model_name: str
    dim: int

    def encode(self, texts: Sequence[str], *, batch_size: int = 32) -> np.ndarray: ...


@dataclass(frozen=True, slots=True)
class EmbeddingBatchResult:
    """批量向量化结果（含跨 job 缓存命中统计）。"""

    model_name: str
    dim: int
    vectors_by_hash: dict[str, np.ndarray]
    unique_count: int
    cache_hits: int
    computed_count: int


_DOMAIN_PREFIX_RE = re.compile(r"^\[([^\]]+)\]\s*(.*)$")
_KNOWN_DOMAINS: tuple[str, ...] = (
    "售后退款",
    "订单物流",
    "发票税务",
    "账户安全",
    "优惠活动",
    "产品咨询",
    "技术研发",
    "其他",
)
_KNOWN_DOMAIN_INDEX = {name: idx for idx, name in enumerate(_KNOWN_DOMAINS)}
_DOMAIN_SLOTS = 32
_DOMAIN_WEIGHT = 0.75
_TEXT_WEIGHT = math.sqrt(1.0 - _DOMAIN_WEIGHT * _DOMAIN_WEIGHT)


def format_text_for_embedding(task_summary: str, domain: str | None = None) -> str:
    """为向量化构造带可选领域锚点前缀的文本（未识别/其他域保持原摘要）。"""
    clean_summary = normalize_text_for_hash(task_summary)
    clean_domain = normalize_text_for_hash(domain or "")
    if clean_domain and clean_domain not in ("其他", "未知"):
        return f"[{clean_domain}] {clean_summary}".strip()
    return clean_summary


def normalize_text_for_hash(text: str) -> str:
    """归一化空白，提升重复提问的缓存命中率。"""
    return " ".join((text or "").split()).strip()


def text_hash_for_embedding(text: str) -> str:
    """计算向量缓存主键 SHA-256。"""
    normalized = normalize_text_for_hash(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class DeterministicNgramBackend:
    """确定性中文字符 n-gram + 词项特征哈希向量化（256 维 L2 归一化）。"""

    model_name = "local-ngram-256"
    dim = 256

    def encode(self, texts: Sequence[str], *, batch_size: int = 32) -> np.ndarray:
        del batch_size
        n = len(texts)
        if n == 0:
            return np.zeros((0, self.dim), dtype=np.float32)

        dim = self.dim
        crc32 = zlib.crc32
        adler32 = zlib.adler32
        mat = np.zeros((n, dim), dtype=np.float32)
        for row_idx, raw in enumerate(texts):
            norm = normalize_text_for_hash(raw)
            if not norm:
                mat[row_idx, 0] = 1.0
                continue

            dom_match = _DOMAIN_PREFIX_RE.match(norm)
            domain_tag = dom_match.group(1).strip() if dom_match else ""
            body_text = (dom_match.group(2) if dom_match else norm).lower()

            if domain_tag:
                # 领域子空间（0..31）+ 文本子空间（32..255）融合，避免小样本跨领域混簇
                dom_idx = _KNOWN_DOMAIN_INDEX.get(domain_tag)
                if dom_idx is None:
                    dom_idx = len(_KNOWN_DOMAINS) + (
                        crc32(domain_tag.encode("utf-8")) % (_DOMAIN_SLOTS - len(_KNOWN_DOMAINS))
                    )
                text_dim = dim - _DOMAIN_SLOTS
                text_buf = [0.0] * text_dim
                compact = body_text.replace(" ", "")
                length = len(compact)
                for size, weight in ((1, 1.0), (2, 1.5), (3, 1.5)):
                    prefix = f"{size}:"
                    limit = length - size + 1
                    if limit > 0:
                        for i in range(limit):
                            raw_b = (prefix + compact[i : i + size]).encode("utf-8")
                            col = crc32(raw_b) % text_dim
                            text_buf[col] += weight if (adler32(raw_b) & 1) == 0 else -weight

                for word in body_text.split():
                    if len(word) >= 2:
                        raw_b = ("w:" + word).encode("utf-8")
                        col = crc32(raw_b) % text_dim
                        text_buf[col] += 1.0 if (adler32(raw_b) & 1) == 0 else -1.0

                text_vec = np.asarray(text_buf, dtype=np.float32)
                t_norm = float(np.linalg.norm(text_vec))
                mat[row_idx, dom_idx] = _DOMAIN_WEIGHT if t_norm > 1e-12 else 1.0
                if t_norm > 1e-12:
                    mat[row_idx, _DOMAIN_SLOTS:] = (text_vec / t_norm) * _TEXT_WEIGHT
                continue

            norm_lower = norm.lower()
            # 在 Python 局部列表累加哈希特征，避免循环内逐元素跨 Python->NumPy 索引写入
            buf = [0.0] * dim
            compact = norm_lower.replace(" ", "")
            length = len(compact)
            for size, weight in ((1, 1.0), (2, 1.5), (3, 1.5)):
                prefix = f"{size}:"
                limit = length - size + 1
                if limit > 0:
                    for i in range(limit):
                        raw_b = (prefix + compact[i : i + size]).encode("utf-8")
                        col = crc32(raw_b) % dim
                        buf[col] += weight if (adler32(raw_b) & 1) == 0 else -weight

            for word in norm_lower.split():
                if len(word) >= 2:
                    raw_b = ("w:" + word).encode("utf-8")
                    col = crc32(raw_b) % dim
                    buf[col] += 1.0 if (adler32(raw_b) & 1) == 0 else -1.0

            mat[row_idx] = buf

        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        zero_mask = norms[:, 0] <= 1e-12
        if np.any(zero_mask):
            mat[zero_mask, 0] = 1.0
            norms[zero_mask, 0] = 1.0
        mat /= norms
        return mat


class SentenceTransformerBackend:
    """本地 sentence-transformers（BAAI/bge-m3）向量化封装。"""

    def __init__(self, model_name: str, *, local_files_only: bool = True) -> None:
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self._model = SentenceTransformer(
            model_name,
            device="cpu",
            local_files_only=local_files_only,
        )
        self.dim = int(self._model.get_sentence_embedding_dimension() or 1024)

    def encode(self, texts: Sequence[str], *, batch_size: int = 32) -> np.ndarray:
        arr = self._model.encode(
            list(texts),
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(arr, dtype=np.float32)


def resolve_embedding_backend(config: ClusteringConfig) -> EmbeddingBackend:
    """按配置选择本地 bge-m3 或确定性离线快速向量后端。"""
    if config.embedding_provider == "local_fast":
        return DeterministicNgramBackend()

    has_st = importlib.util.find_spec("sentence_transformers") is not None
    if config.embedding_provider == "bge-m3":
        if not has_st:
            raise RuntimeError(
                "已指定 embedding_provider='bge-m3'，但未安装 sentence-transformers（可安装 .[ml]）"
            )
        return SentenceTransformerBackend(config.embedding_model, local_files_only=False)

    # auto 模式：优先加载本地已缓存的 bge-m3，否则回退确定性向量后端
    if has_st:
        try:
            return SentenceTransformerBackend(config.embedding_model, local_files_only=True)
        except Exception:
            pass
    return DeterministicNgramBackend()


def decode_vector(blob: bytes, dim: int) -> np.ndarray:
    """将数据库存储的字节流还原为只读/可拷贝的 float32 向量。"""
    arr = np.frombuffer(blob, dtype=np.float32)
    if arr.shape[0] != dim:
        raise ValueError(f"向量维度不匹配：期望 {dim}，实际 {arr.shape[0]}")
    return arr.copy()


def embed_texts_with_cache(
    db: Session,
    texts: Sequence[str],
    *,
    config: ClusteringConfig,
    backend: EmbeddingBackend | None = None,
) -> EmbeddingBatchResult:
    """对文本列表去重、复用 embeddings 缓存表，并按 batch_size 计算缺失向量落库。"""
    active_backend = backend or resolve_embedding_backend(config)
    model_name = active_backend.model_name
    dim = active_backend.dim

    unique_map: dict[str, str] = {}
    for t in texts:
        norm = normalize_text_for_hash(t)
        th = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        if th not in unique_map:
            unique_map[th] = norm

    if not unique_map:
        return EmbeddingBatchResult(
            model_name=model_name,
            dim=dim,
            vectors_by_hash={},
            unique_count=0,
            cache_hits=0,
            computed_count=0,
        )

    vectors_by_hash: dict[str, np.ndarray] = {}
    all_hashes = list(unique_map.keys())
    for i in range(0, len(all_hashes), 800):
        chunk_hashes = all_hashes[i : i + 800]
        cached_rows = db.scalars(
            select(Embedding).where(
                Embedding.model == model_name,
                Embedding.text_hash.in_(chunk_hashes),
            )
        ).all()
        for row in cached_rows:
            vectors_by_hash[row.text_hash] = decode_vector(row.vector, row.dim)

    cache_hits = len(vectors_by_hash)
    missing_hashes = [h for h in all_hashes if h not in vectors_by_hash]
    computed_count = len(missing_hashes)

    batch_size = max(1, config.batch_size)
    new_rows: list[dict[str, object]] = []
    for start in range(0, len(missing_hashes), batch_size):
        batch_hashes = missing_hashes[start : start + batch_size]
        batch_texts = [unique_map[h] for h in batch_hashes]
        encoded = active_backend.encode(batch_texts, batch_size=batch_size)
        for idx, h in enumerate(batch_hashes):
            vec = np.asarray(encoded[idx], dtype=np.float32)
            vectors_by_hash[h] = vec
            new_rows.append(
                {
                    "id": f"emb_{uuid.uuid4().hex[:14]}",
                    "text_hash": h,
                    "model": model_name,
                    "dim": int(vec.shape[0]),
                    "vector": vec.tobytes(),
                }
            )

    if new_rows:
        for start in range(0, len(new_rows), 500):
            stmt = sqlite_insert(Embedding).values(new_rows[start : start + 500])
            stmt = stmt.on_conflict_do_nothing(index_elements=["text_hash", "model"])
            db.execute(stmt)
        db.commit()

    return EmbeddingBatchResult(
        model_name=model_name,
        dim=dim,
        vectors_by_hash=vectors_by_hash,
        unique_count=len(unique_map),
        cache_hits=cache_hits,
        computed_count=computed_count,
    )
