"""批量命名（8 簇×5 样本）与二级聚合（禁止喂向量）契约单元测试。"""

import json
from dataclasses import dataclass

import pytest

from app.analysis.naming import (
    ClusterNamingInput,
    aggregate_l2_categories,
    name_l1_clusters_in_batches,
)
from app.llm.interfaces import LLMMessage, ProviderResponse, StructuredResult, TokenUsage
from app.llm.providers.mock import MockLLMProvider
from app.schemas.privacy import ClusteringConfig


@dataclass
class _SpyLLMClient:
    """记录每次调用的 payload 与次数，验证批量分片与无向量约束。"""

    provider: MockLLMProvider
    calls: list[dict]

    async def complete_structured(
        self,
        *,
        task: str,
        messages: list[LLMMessage],
        schema,
        model_role: str = "strong",
        temperature: float = 0.2,
        prompt_version: str = "v0.1",
        job_id: str | None = None,
    ) -> StructuredResult:
        user_msg = next(m.content for m in messages if m.role == "user")
        payload = json.loads(user_msg)
        self.calls.append(
            {
                "task": task,
                "model_role": model_role,
                "temperature": temperature,
                "payload": payload,
            }
        )
        resp: ProviderResponse = await self.provider.generate(
            model="mock",
            messages=messages,
            temperature=temperature,
            response_mode="json_schema",
            json_schema=schema.model_json_schema(),
        )
        parsed = schema.model_validate_json(resp.text)
        return StructuredResult(
            parsed=parsed,
            raw=resp.text,
            usage=TokenUsage(tokens_in=resp.usage.tokens_in, tokens_out=resp.usage.tokens_out),
            cost=0.002,
            cache_hit=False,
        )


@pytest.mark.asyncio
async def test_batch_naming_8_per_call_and_top60_cap() -> None:
    spy = _SpyLLMClient(provider=MockLLMProvider(), calls=[])
    cfg = ClusteringConfig(max_named_clusters=60)

    # 构造 65 个普通簇 + 1 个 outlier，验证严格只命名 Top 60（ceil(60/8)=8 次）且每簇最多 5 条样本
    inputs = [
        ClusterNamingInput(
            cluster_id=f"c_{i:03d}",
            size=200 - i,
            is_outlier=False,
            sample_summaries=[f"退款到账咨询样本 {i}-{k}" for k in range(8)],
        )
        for i in range(65)
    ]
    inputs.append(
        ClusterNamingInput(
            cluster_id="c_outlier",
            size=12,
            is_outlier=True,
            sample_summaries=["杂项样本"],
        )
    )

    named_map, total_cost, llm_calls = await name_l1_clusters_in_batches(
        inputs,
        total_conversations=10000,
        llm=spy,
        config=cfg,
    )

    assert llm_calls == 8
    assert len(spy.calls) == 8
    assert total_cost > 0
    for call in spy.calls:
        assert call["model_role"] == "strong"
        assert len(call["payload"]["clusters"]) <= 8
        for c in call["payload"]["clusters"]:
            assert len(c["samples"]) <= 5

    # 第 61~65 个长尾簇应走低成本兜底命名而不调用 LLM
    assert named_map["c_060"].named_by_llm is False
    assert "长尾" in named_map["c_060"].name
    assert named_map["c_outlier"].is_outlier is True


@pytest.mark.asyncio
async def test_level2_grouping_never_feeds_vectors_and_handles_over_20_clusters() -> None:
    spy = _SpyLLMClient(provider=MockLLMProvider(), calls=[])
    cfg = ClusteringConfig(random_state=42)

    clusters = [
        ClusterNamingInput(
            cluster_id=f"c_{i:02d}",
            size=50 - i,
            is_outlier=False,
            sample_summaries=[
                ["退款进度何时到账", "快递一直不揽收", "专票抬头怎么修改", "接口返回 500 报错"][
                    i % 4
                ]
            ],
        )
        for i in range(24)
    ]
    named_map, _, _ = await name_l1_clusters_in_batches(
        clusters,
        total_conversations=1200,
        llm=spy,
        config=cfg,
    )
    spy.calls.clear()

    drafts, _, group_calls = await aggregate_l2_categories(
        named_map,
        llm=spy,
        config=cfg,
    )

    assert group_calls == 1
    assert len(spy.calls) == 1
    sent = spy.calls[0]["payload"]["clusters"]
    assert len(sent) == 24
    for item in sent:
        assert set(item.keys()) <= {"cluster_id", "name", "description", "share", "candidate_group"}
        assert "vector" not in item and "embedding" not in item

    covered = [cid for d in drafts for cid in d.child_cluster_ids]
    assert len(covered) == 24
    assert all(d.rationale for d in drafts)
