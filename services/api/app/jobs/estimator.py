"""任务创建前的纯本地成本与时长预估（不依赖 app.llm 模块，保持接口层隔离）。"""

import hashlib
from collections.abc import Sequence
from pathlib import Path

from app.core.errors import AppError
from app.schemas.privacy import ModelPricing

_PROMPTS_ROOT = Path(__file__).resolve().parents[2] / "prompts"
_ESTIMATED_OUTPUT_TOKENS = 180
_ESTIMATED_PROMPT_OVERHEAD_TOKENS = 360
_RETRY_REDUNDANCY_FACTOR = 1.1


def resolve_prompt_fingerprint(task: str, version: str) -> str:
    """读取 Prompt 文件内容并计算版本指纹（如 v0.3@85f02535）。"""
    clean_ver = version.split("@", 1)[0]
    path = _PROMPTS_ROOT / task / f"{clean_ver}.md"
    if not path.is_file():
        raise AppError(
            code="E_PROMPT_NOT_FOUND",
            message=f"未找到 Prompt 模板：{task}/{clean_ver}",
            status_code=404,
            details={"task": task, "version": clean_ver},
        )
    raw = path.read_text(encoding="utf-8")
    file_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return f"{clean_ver}@{file_hash}"


def estimate_job_cost_and_duration(
    sample_texts: Sequence[str],
    total_conversations: int,
    *,
    model: str,
    pricing: dict[str, ModelPricing],
    concurrency: int = 16,
    max_stage: str = "evalgen",
    template: str = "full_report",
) -> tuple[int, int, float, int]:
    """根据抽样 20 条实测平均 token 估算成本与时长（公式对齐 01 §6.3 并随模板联动）。"""
    if total_conversations <= 0:
        return 0, 0, 0.0, 0

    if sample_texts:
        avg_conv_tokens = sum(max(1, int(len(t) / 1.6)) for t in sample_texts) / len(sample_texts)
    else:
        avg_conv_tokens = 200.0

    avg_in = int(round(avg_conv_tokens + _ESTIMATED_PROMPT_OVERHEAD_TOKENS))
    avg_out = _ESTIMATED_OUTPUT_TOKENS

    price = pricing.get(model) or ModelPricing(in_per_1m=2.0, out_per_1m=8.0)
    per_item = (avg_in / 1_000_000.0) * price.in_per_1m + (
        avg_out / 1_000_000.0
    ) * price.out_per_1m

    eff_conc = max(1, concurrency)
    base_duration = max(2, int(round((total_conversations * 2.0) / eff_conc)))

    if max_stage == "label":
        fixed_item = 0.0
        duration_sec = max(2, int(round(base_duration * 0.65)))
    elif max_stage == "name":
        fixed_item = 0.02 if total_conversations >= 10 else 0.0
        duration_sec = max(2, int(round(base_duration * 0.78)))
    elif template == "eval_only":
        fixed_item = 0.035 if total_conversations >= 10 else 0.0
        duration_sec = max(2, int(round(base_duration * 0.88)))
    else:
        fixed_item = 0.05 if total_conversations >= 10 else 0.0
        duration_sec = base_duration

    total_cost = round(total_conversations * per_item * _RETRY_REDUNDANCY_FACTOR + fixed_item, 4)
    return avg_in, avg_out, total_cost, duration_sec
