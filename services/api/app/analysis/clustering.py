"""HDBSCAN 密度聚类、可选降维与确定性可复现分配（B4）。"""

import importlib.util
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from sklearn.cluster import HDBSCAN, KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.metrics import adjusted_rand_score
from sklearn.preprocessing import normalize

from app.schemas.privacy import ClusteringConfig


@dataclass(frozen=True, slots=True)
class RawClusterGroup:
    """单个一级机器聚类簇产出（含质心排名 Top-5 代表样本）。"""

    temp_id: str
    is_outlier: bool
    member_ids: list[str]
    member_probs: dict[str, float]
    sample_ids: list[str]


@dataclass(frozen=True, slots=True)
class ClusteringResult:
    """整轮一级聚类产出快照。"""

    groups: list[RawClusterGroup]
    reduced_used: bool
    effective_min_cluster_size: int
    effective_min_samples: int


def _reduce_dimensions(vectors: np.ndarray, config: ClusteringConfig) -> tuple[np.ndarray, bool]:
    """当 N > umap_threshold 时按固定随机种子降维（UMAP 优先，否则 TruncatedSVD）。"""
    n_samples, n_dims = vectors.shape
    if n_samples <= config.umap_threshold or n_dims <= config.umap_n_components:
        return vectors, False

    target_dim = min(config.umap_n_components, n_dims - 1, n_samples - 1)
    if target_dim < 2:
        return vectors, False

    if importlib.util.find_spec("umap") is not None:
        try:
            import umap

            reducer = umap.UMAP(
                n_components=target_dim,
                metric="cosine",
                random_state=config.random_state,
                n_jobs=1,
            )
            reduced = np.asarray(reducer.fit_transform(vectors), dtype=np.float32)
            return normalize(reduced, norm="l2").astype(np.float32), True
        except Exception:
            pass

    svd = TruncatedSVD(n_components=target_dim, random_state=config.random_state)
    reduced = np.asarray(svd.fit_transform(vectors), dtype=np.float32)
    return normalize(reduced, norm="l2").astype(np.float32), True


def _pick_representative_samples(
    conv_ids: Sequence[str],
    vectors: np.ndarray,
    member_indices: Sequence[int],
    *,
    top_k: int = 5,
) -> list[str]:
    """选取与簇质心余弦相似度最高的 Top-K 代表会话（同分按 ID 稳定排序）。"""
    if not member_indices:
        return []
    sub = vectors[list(member_indices)]
    centroid = sub.mean(axis=0)
    c_norm = float(np.linalg.norm(centroid))
    if c_norm > 1e-12:
        centroid = centroid / c_norm
    sims = sub @ centroid
    ranked = sorted(
        zip(member_indices, sims, strict=True),
        key=lambda item: (-float(item[1]), conv_ids[item[0]]),
    )
    return [conv_ids[idx] for idx, _ in ranked[:top_k]]


def run_hdbscan_clustering(
    conversation_ids: Sequence[str],
    vectors: np.ndarray,
    *,
    config: ClusteringConfig,
) -> ClusteringResult:
    """对输入会话向量执行确定性 HDBSCAN 聚类，保证同参数重跑 ARI = 1.0。"""
    n = len(conversation_ids)
    if n == 0:
        return ClusteringResult(
            groups=[],
            reduced_used=False,
            effective_min_cluster_size=config.min_cluster_size_floor,
            effective_min_samples=config.min_samples,
        )

    # 按 conversation_id 稳定排序，消除输入顺序差异导致的浮点微差
    order = sorted(range(n), key=lambda idx: conversation_ids[idx])
    sorted_cids = [conversation_ids[i] for i in order]
    sorted_vecs = normalize(np.asarray(vectors[order], dtype=np.float32), norm="l2")

    raw_mcs = max(config.min_cluster_size_floor, math.ceil(n * config.min_cluster_size_ratio))
    eff_mcs = raw_mcs if n >= raw_mcs * 2 else max(2, min(raw_mcs, max(2, n // 4)))
    eff_ms = max(1, min(config.min_samples, eff_mcs))

    if n < 4:
        sample_ids = _pick_representative_samples(sorted_cids, sorted_vecs, list(range(n)))
        return ClusteringResult(
            groups=[
                RawClusterGroup(
                    temp_id="l1_000",
                    is_outlier=False,
                    member_ids=sorted_cids,
                    member_probs={cid: 1.0 for cid in sorted_cids},
                    sample_ids=sample_ids,
                )
            ],
            reduced_used=False,
            effective_min_cluster_size=eff_mcs,
            effective_min_samples=eff_ms,
        )

    feature_matrix, reduced_used = _reduce_dimensions(sorted_vecs, config)

    clusterer = HDBSCAN(
        min_cluster_size=eff_mcs,
        min_samples=eff_ms,
        metric="euclidean",
        cluster_selection_method="eom",
        copy=True,
    )
    raw_labels = clusterer.fit_predict(feature_matrix)
    raw_probs = getattr(clusterer, "probabilities_", None)
    if raw_probs is None:
        raw_probs = np.ones(n, dtype=np.float32)

    non_noise_unique = {int(lbl) for lbl in raw_labels if int(lbl) >= 0}
    if not non_noise_unique:
        # 全部被判为噪声时使用固定随机种子 KMeans 确定性兜底，确保产出可读结构
        k = min(max(2, n // max(eff_mcs, 3)), 10, n)
        if k >= 2:
            km = KMeans(n_clusters=k, random_state=config.random_state, n_init="auto")
            raw_labels = km.fit_predict(feature_matrix)
            raw_probs = np.ones(n, dtype=np.float32)
        else:
            raw_labels = np.zeros(n, dtype=np.int32)
            raw_probs = np.ones(n, dtype=np.float32)

    grouped_indices: dict[int, list[int]] = defaultdict(list)
    for pos, lbl in enumerate(raw_labels):
        grouped_indices[int(lbl)].append(pos)

    non_noise_items = [
        (lbl, idxs) for lbl, idxs in grouped_indices.items() if lbl >= 0
    ]
    non_noise_items.sort(key=lambda item: (-len(item[1]), sorted_cids[item[1][0]]))

    groups: list[RawClusterGroup] = []
    for seq_idx, (_, idxs) in enumerate(non_noise_items):
        member_ids = [sorted_cids[i] for i in idxs]
        member_probs = {sorted_cids[i]: round(float(raw_probs[i]), 4) for i in idxs}
        sample_ids = _pick_representative_samples(sorted_cids, sorted_vecs, idxs)
        groups.append(
            RawClusterGroup(
                temp_id=f"l1_{seq_idx:03d}",
                is_outlier=False,
                member_ids=member_ids,
                member_probs=member_probs,
                sample_ids=sample_ids,
            )
        )

    outlier_idxs = grouped_indices.get(-1, [])
    if outlier_idxs:
        member_ids = [sorted_cids[i] for i in outlier_idxs]
        member_probs = {sorted_cids[i]: round(float(raw_probs[i]), 4) for i in outlier_idxs}
        sample_ids = _pick_representative_samples(sorted_cids, sorted_vecs, outlier_idxs)
        groups.append(
            RawClusterGroup(
                temp_id="l1_outlier",
                is_outlier=True,
                member_ids=member_ids,
                member_probs=member_probs,
                sample_ids=sample_ids,
            )
        )

    return ClusteringResult(
        groups=groups,
        reduced_used=reduced_used,
        effective_min_cluster_size=eff_mcs,
        effective_min_samples=eff_ms,
    )


def compute_ari(
    assignments_a: Mapping[str, str],
    assignments_b: Mapping[str, str],
) -> tuple[float, int]:
    """计算两次聚类在共享会话集合上的 Adjusted Rand Index（ARI）。"""
    shared = sorted(set(assignments_a.keys()) & set(assignments_b.keys()))
    if len(shared) < 2:
        return 1.0 if len(shared) == len(assignments_a) == len(assignments_b) else 0.0, len(shared)
    labels_a = [assignments_a[cid] for cid in shared]
    labels_b = [assignments_b[cid] for cid in shared]
    score = float(adjusted_rand_score(labels_a, labels_b))
    return round(score, 6), len(shared)
