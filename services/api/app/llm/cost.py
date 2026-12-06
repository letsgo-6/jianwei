"""LLM Token 成本计算与 20 条抽样预算预估。"""

from collections.abc import Sequence

from app.schemas.privacy import ModelPricing

DEFAULT_PRICING: dict[str, ModelPricing] = {
    "deepseek-chat": ModelPricing(in_per_1m=2.0, out_per_1m=8.0),
    "qwen-plus": ModelPricing(in_per_1m=4.0, out_per_1m=12.0),
    "mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0),
}

_ESTIMATED_OUTPUT_TOKENS = 180
_ESTIMATED_PROMPT_OVERHEAD_TOKENS = 360
_RETRY_REDUNDANCY_FACTOR = 1.1


def estimate_text_tokens(text: str) -> int:
    """按中英混排估算 token 数（约 1.6 字符 / token，偏保守避免低估）。"""
    if not text:
        return 0
    return max(1, int(len(text) / 1.6))


def calculate_cost(
    model: str,
    tokens_in: int,
    tokens_out: int,
    pricing: dict[str, ModelPricing] | None = None,
) -> float:
    """按 1M tokens 单价计算人民币费用，保留 6 位小数以便高精度累加。"""
    table = pricing or DEFAULT_PRICING
    price = (
        table.get(model)
        or DEFAULT_PRICING.get(model)
        or ModelPricing(in_per_1m=2.0, out_per_1m=8.0)
    )
    cost = (tokens_in / 1_000_000.0) * price.in_per_1m + (
        tokens_out / 1_000_000.0
    ) * price.out_per_1m
    return round(cost, 6)


def estimate_job_cost(
    sample_texts: Sequence[str],
    total_conversations: int,
    model: str,
    pricing: dict[str, ModelPricing] | None = None,
    concurrency: int = 16,
) -> tuple[int, int, float, int]:
    """根据导入抽样 20 条实测平均 token 估算成本与耗时（公式对齐 01 §6.3）。"""
    if total_conversations <= 0:
        return 0, 0, 0.0, 0

    if sample_texts:
        avg_conv_tokens = sum(estimate_text_tokens(t) for t in sample_texts) / len(sample_texts)
    else:
        avg_conv_tokens = 200.0

    avg_in = int(round(avg_conv_tokens + _ESTIMATED_PROMPT_OVERHEAD_TOKENS))
    avg_out = _ESTIMATED_OUTPUT_TOKENS

    per_item_cost = calculate_cost(model, avg_in, avg_out, pricing)
    # 预估 = 样本数 × 单条成本 × 1.1(重试冗余) + 固定项（后续阶段基础命名预留）
    fixed_item = 0.05 if total_conversations >= 10 else 0.0
    total_cost = round(
        total_conversations * per_item_cost * _RETRY_REDUNDANCY_FACTOR + fixed_item,
        4,
    )

    # 典型速率约 2 秒/条，按并发折算并设最小 2 秒
    eff_conc = max(1, concurrency)
    est_seconds = max(2, int(round((total_conversations * 2.0) / eff_conc)))
    return avg_in, avg_out, total_cost, est_seconds
