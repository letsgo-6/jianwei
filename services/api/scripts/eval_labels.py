"""50 条校准集离线质量评测脚本，写入 eval_runs 并输出 PRD §10 版本对比表行。"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.analysis.labeling import label_single_conversation
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.prompts.loader import load_prompt
from app.llm.providers.mock import MockLLMProvider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider
from app.models.eval import EvalRun
from app.privacy.settings_service import get_model_routing, get_pricing
from app.schemas.privacy import ModelRoutingConfig

_DEFAULT_CALIBRATION_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "gold" / "calibration_50.jsonl"
)


@dataclass(slots=True)
class _EvalMessage:
    id: str
    role: str
    content: str
    turn: int
    redacted_at: datetime


def cohens_kappa(y_true: list[bool], y_pred: list[bool]) -> float:
    """计算二分类（是否失败）Cohen's Kappa 一致性系数。"""
    n = len(y_true)
    if n == 0:
        return 0.0
    tp = sum(1 for a, b in zip(y_true, y_pred, strict=True) if a and b)
    tn = sum(1 for a, b in zip(y_true, y_pred, strict=True) if not a and not b)
    fp = sum(1 for a, b in zip(y_true, y_pred, strict=True) if not a and b)
    fn = sum(1 for a, b in zip(y_true, y_pred, strict=True) if a and not b)

    po = (tp + tn) / n
    p_yes_true = (tp + fn) / n
    p_yes_pred = (tp + fp) / n
    p_no_true = (tn + fp) / n
    p_no_pred = (tn + fn) / n
    pe = p_yes_true * p_yes_pred + p_no_true * p_no_pred
    if abs(1.0 - pe) < 1e-9:
        return 1.0 if abs(po - 1.0) < 1e-9 else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def compute_domain_f1(y_true: list[str], y_pred: list[str]) -> dict[str, float]:
    """计算各业务大类 F1 分数。"""
    labels = sorted(set(y_true) | set(y_pred))
    scores: dict[str, float] = {}
    for lbl in labels:
        tp = sum(1 for a, b in zip(y_true, y_pred, strict=True) if a == lbl and b == lbl)
        fp = sum(1 for a, b in zip(y_true, y_pred, strict=True) if a != lbl and b == lbl)
        fn = sum(1 for a, b in zip(y_true, y_pred, strict=True) if a == lbl and b != lbl)
        denom = 2 * tp + fp + fn
        scores[lbl] = round((2 * tp / denom) if denom > 0 else 0.0, 4)
    return scores


async def run_evaluation(
    *,
    prompt_version: str,
    provider_name: str = "mock",
    calibration_path: Path = _DEFAULT_CALIBRATION_PATH,
    write_db: bool = True,
) -> dict[str, object]:
    """对 50 条校准集跑一次评测并计算全部质量指标。"""
    raw_lines = [
        ln for ln in calibration_path.read_text(encoding="utf-8").splitlines() if ln.strip()
    ]
    dataset_hash = hashlib.sha256("\n".join(raw_lines).encode("utf-8")).hexdigest()[:12]
    prompt_tpl = load_prompt("label", prompt_version)

    settings = get_settings()
    pricing = None
    if provider_name == "openai_compatible":
        with SessionLocal() as db:
            saved_routing = get_model_routing(db)
            pricing = get_pricing(db)
        resolved_base_url = saved_routing.base_url.strip() or settings.llm_base_url.strip()
        provider = OpenAICompatibleProvider(
            base_url=resolved_base_url,
            api_key=settings.llm_api_key,
        )
        routing = saved_routing.model_copy(
            update={"provider": "openai_compatible", "base_url": resolved_base_url}
        )
    else:
        provider = MockLLMProvider()
        routing = ModelRoutingConfig(provider="mock", cheap="mock")

    gateway = LLMGateway(
        provider=provider,
        routing=routing,
        pricing=pricing,
        cache=LLMCache(None),
        session_factory=None,
        retry_delays=(0.05, 0.1),
    )

    true_domains: list[str] = []
    pred_domains: list[str] = []
    true_failed: list[bool] = []
    pred_failed: list[bool] = []
    failure_tp: dict[str, int] = {}
    failure_total: dict[str, int] = {}
    evidence_valid_count = 0
    total_cost = 0.0
    total_tokens_in = 0
    total_tokens_out = 0
    now = datetime.now(UTC)
    parsed_rows = [json.loads(line) for line in raw_lines]
    sem = asyncio.Semaphore(16 if provider_name == "openai_compatible" else 32)
    t0 = time.perf_counter()

    async def _eval_row(row: dict[str, object]) -> tuple[dict[str, object], object]:
        cid = str(row["conversation_id"])
        raw_msgs = row["messages"]
        assert isinstance(raw_msgs, list)
        msgs = [
            _EvalMessage(
                id=f"{cid}_m{m['turn']}",
                role=m["role"],
                content=m["content"],
                turn=int(m["turn"]),
                redacted_at=now,
            )
            for m in raw_msgs
        ]
        async with sem:
            res = await label_single_conversation(
                cid,
                msgs,
                llm=gateway,
                prompt_template=prompt_tpl,
                model_role="cheap",
            )
        return row, res

    eval_outputs = await asyncio.gather(*[_eval_row(row) for row in parsed_rows])
    duration_sec = round(time.perf_counter() - t0, 2)

    for row, res in eval_outputs:
        total_cost += res.cost
        total_tokens_in += res.usage.tokens_in
        total_tokens_out += res.usage.tokens_out

        true_domains.append(str(row["domain"]))
        pred_domains.append(res.parsed.domain)

        t_is_fail = row["outcome"] in ("失败", "部分成功")
        p_is_fail = res.parsed.outcome in ("失败", "部分成功")
        true_failed.append(t_is_fail)
        pred_failed.append(p_is_fail)

        for ft in row.get("failure_types", []):  # type: ignore[union-attr]
            failure_total[ft] = failure_total.get(ft, 0) + 1
            if ft in res.parsed.failure_types:
                failure_tp[ft] = failure_tp.get(ft, 0) + 1

        if res.evidence_valid:
            evidence_valid_count += 1

    n = len(raw_lines)
    domain_acc = round(
        sum(1 for a, b in zip(true_domains, pred_domains, strict=True) if a == b) / n,
        4,
    )
    domain_f1 = compute_domain_f1(true_domains, pred_domains)
    kappa = cohens_kappa(true_failed, pred_failed)
    failure_recall = {
        ft: round(failure_tp.get(ft, 0) / cnt, 4)
        for ft, cnt in sorted(failure_total.items())
    }
    evidence_valid_rate = round(evidence_valid_count / n, 4)
    model_name = gateway.resolve_model("cheap")

    if write_db:
        with SessionLocal() as db:
            db.add(
                EvalRun(
                    id=f"er_{uuid.uuid4().hex[:12]}",
                    label_prompt_version=prompt_tpl.full_version,
                    model=model_name,
                    dataset_hash=dataset_hash,
                    domain_accuracy=domain_acc,
                    domain_f1=domain_f1,
                    kappa=kappa,
                    failure_recall=failure_recall,
                    evidence_valid_rate=evidence_valid_rate,
                    sample_size=n,
                )
            )
            db.commit()

    macro_domain_f1 = (
        round(sum(domain_f1.values()) / len(domain_f1), 4) if domain_f1 else 0.0
    )
    return {
        "prompt_version": prompt_tpl.full_version,
        "model": model_name,
        "sample_size": n,
        "domain_accuracy": domain_acc,
        "domain_f1": domain_f1,
        "macro_domain_f1": macro_domain_f1,
        "kappa": kappa,
        "failure_recall": failure_recall,
        "evidence_valid_rate": evidence_valid_rate,
        "duration_sec": duration_sec,
        "tokens_in": total_tokens_in,
        "tokens_out": total_tokens_out,
        "total_cost": round(total_cost, 6),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="运行见微打标质量校准评测")
    parser.add_argument(
        "--prompt-version",
        default="v0.3",
        help="Prompt 版本（如 v0.1/v0.2/v0.3/v0.4）",
    )
    parser.add_argument(
        "--provider",
        default="mock",
        choices=["mock", "openai_compatible"],
        help="底层模型供应方",
    )
    parser.add_argument(
        "--dataset-path",
        default=str(_DEFAULT_CALIBRATION_PATH),
        help="校准标注集 JSONL 路径（如 calibration_50.jsonl 或 gold_200.jsonl）",
    )
    parser.add_argument("--write-db", action="store_true", help="是否写入 eval_runs 表")
    args = parser.parse_args()

    result = asyncio.run(
        run_evaluation(
            prompt_version=args.prompt_version,
            provider_name=args.provider,
            calibration_path=Path(args.dataset_path),
            write_db=args.write_db,
        )
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(
        f"\n| {result['prompt_version']} | {result['model']} | {result['sample_size']} "
        f"| {result['domain_accuracy']:.1%} | {result['kappa']:.3f} "
        f"| {result['evidence_valid_rate']:.1%} | ¥{result['total_cost']:.4f} |"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
