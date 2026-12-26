"""确定性离线 Mock LLM Provider（支撑 B3 无外网测试、压测与 Prompt 质量校准对比）。"""

import asyncio
import json
import re
from typing import Any, Literal

from app.llm.cost import estimate_text_tokens
from app.llm.interfaces import LLMMessage, ProviderResponse, TokenUsage

_TURN_LINE_RE = re.compile(r"^\[(?:user|assistant|system|other)#\d+\]\s*(.+)$")
_USER_TURN_LINE_RE = re.compile(r"^\[user#\d+\]\s*(.+)$")

_DOMAIN_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "技术研发",
        (
            "pandas",
            "sql",
            "python",
            "asyncio",
            "tailwind",
            "429",
            "api",
            "报错",
            "keyerror",
            "sqlite",
            "fastapi",
            "turbopack",
            "next.js",
        ),
    ),
    ("发票税务", ("发票", "抬头", "专票", "红冲", "税号", "开票", "数电")),
    ("优惠活动", ("优惠券", "满减", "红包", "折扣", "叠加")),
    (
        "账户安全",
        ("锁定", "解冻", "密码", "续费", "会员", "实名", "验证码", "登录", "注销", "扣费"),
    ),
    (
        "订单物流",
        (
            "收货地址",
            "快递",
            "物流",
            "揽收",
            "发货",
            "丢件",
            "催件",
            "取件",
            "急送",
            "漏发",
            "拦截",
            "包裹",
        ),
    ),
    ("售后退款", ("退款", "退货", "拒退", "到账", "赔付", "售后", "换货", "退税")),
    ("产品咨询", ("导出", "对账单", "批量导入", "看板", "套餐", "席位")),
)

_FAILURE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("F-HAL", ("smart_merge", "magic_cache", "不存在的", "瞎编", "编造", "假接口", "fake_api")),
    ("F-REF", ("无法回答", "无权处理", "拒绝回答", "不在服务范围", "不能为您提供", "无法为您处理")),
    (
        "F-INT",
        ("您问的是退货吗", "你问的是退货吗", "误解", "答偏", "听不懂", "我问的是发票", "退款干嘛"),
    ),
    ("F-TOOL", ("系统报错", "查不到", "接口超时", "500", "工单提交失败", "查询失败")),
    ("F-KNO", ("不清楚最新", "不确定规则", "2023年", "以前的版本", "我不知道")),
    (
        "F-OFF",
        ("请耐心等待", "一直在处理中", "正在处理中", "无法给具体时间", "稍后再试", "感谢您的支持"),
    ),
)

_SIGNAL_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("转人工", ("转人工", "找人工", "人工客服", "真人客服")),
    ("明确表达不满", ("投诉", "太差", "差评", "垃圾", "骗人", "敷衍", "凭什么")),
    ("负向情绪词", ("生气", "崩溃", "无语", "烦死了", "急死", "气死", "失望")),
    ("用户重复提问", ("又问", "问了三遍", "到底什么时候", "还是没回答", "说了几遍")),
    ("会话中断", ("算了不问了", "挂了", "再见吧", "懒得说了")),
)


class MockLLMProvider:
    """确定性离线 Provider，可模拟不同 Prompt 版本与按需延迟。"""

    def __init__(self, *, latency_sec: float = 0.0) -> None:
        self.latency_sec = latency_sec

    async def generate(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.0,
        response_mode: Literal["json_schema", "json_object", "text"] = "text",
        json_schema: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        if self.latency_sec > 0:
            await asyncio.sleep(self.latency_sec)

        system_text = "\n".join(m.content for m in messages if m.role == "system")
        user_text = "\n".join(m.content for m in messages if m.role != "system")
        schema_props = (json_schema or {}).get("properties", {}) if json_schema else {}

        if "items" in schema_props or "BatchClusterNameOutput" in system_text:
            return self._generate_cluster_names(
                model=model,
                messages=messages,
                user_text=user_text,
            )
        if "groups" in schema_props or "Level2GroupingOutput" in system_text:
            return self._generate_level2_groups(
                model=model,
                messages=messages,
                user_text=user_text,
            )
        if "cards" in schema_props or "BatchOpportunityCardOutput" in system_text:
            return self._generate_opportunity_cards(
                model=model,
                messages=messages,
                user_text=user_text,
            )
        if "rubrics" in schema_props or "BatchEvalRubricOutput" in system_text:
            return self._generate_eval_rubrics(
                model=model,
                messages=messages,
                user_text=user_text,
            )

        prompt_tier = self._detect_prompt_tier(system_text)

        turn_contents = self._extract_turn_contents(user_text)
        plain_text = "\n".join(turn_contents) if turn_contents else user_text
        lowered = plain_text.lower()

        # 优先根据用户真实诉求句判断领域；首轮寒暄时跳过，避免误判助手报错文本
        user_turns = self._extract_user_turn_contents(user_text)
        primary_domain_text = (
            turn_contents[0].lower() if (prompt_tier >= 3 and turn_contents) else lowered
        )
        if prompt_tier >= 3 and user_turns:
            first_u = user_turns[0].splitlines()[0].strip()
            if (first_u.startswith("你好，我要咨询") or len(first_u) < 14) and len(user_turns) >= 2:
                # 通用开场含明确领域词时优先保留首轮，否则取全部用户轮拼接
                first_dom = self._match_domain_keyword(first_u.lower())
                if first_dom != "其他":
                    primary_domain_text = first_u.lower()
                else:
                    primary_domain_text = "\n".join(user_turns).lower()
            else:
                primary_domain_text = first_u.lower()

        domain = self._classify_domain(
            primary_domain_text,
            lowered,
            prompt_tier,
        )
        failures = self._classify_failures(lowered, prompt_tier)
        signals = self._classify_signals(plain_text)

        # 判断会话中断信号（最后一句为用户单句追问且过短无助手答复）
        if turn_contents and len(turn_contents) == 1 and len(turn_contents[0]) < 8:
            outcome = "无法判断"
        elif failures:
            if "F-OFF" in failures and len(failures) == 1 and "处理中" in plain_text:
                outcome = "部分成功"
            else:
                outcome = "失败"
        elif signals and ("转人工" in signals or "明确表达不满" in signals):
            outcome = "失败" if prompt_tier >= 2 else "部分成功"
        else:
            outcome = "成功"

        # 确定性提取真实原文子串作为 evidence，摘要优先选用户实质诉求轮
        evidence = self._pick_evidence(turn_contents, failures, signals)
        picked_summary_src = turn_contents[0] if turn_contents else plain_text
        if len(user_turns) >= 2:
            first_u = user_turns[0].splitlines()[0].strip()
            if first_u.startswith("你好，我要咨询") or len(first_u) < 14:
                for u_msg in reversed(user_turns[1:]):
                    first_line = u_msg.splitlines()[0].strip()
                    if len(first_line) >= 10 and not first_line.startswith("订单编号是"):
                        picked_summary_src = first_line
                        break
        task_summary = picked_summary_src.splitlines()[0].strip()[:28] or f"{domain}咨询"

        payload = {
            "task_summary": task_summary,
            "domain": domain,
            "outcome": outcome,
            "failure_types": failures if outcome in ("失败", "部分成功") else [],
            "signals": signals,
            "evidence": evidence,
            "confidence": 0.91 if prompt_tier == 3 else (0.82 if prompt_tier == 2 else 0.72),
        }
        raw_text = json.dumps(payload, ensure_ascii=False)
        tokens_in = sum(estimate_text_tokens(m.content) for m in messages)
        tokens_out = estimate_text_tokens(raw_text)
        return ProviderResponse(
            text=raw_text,
            usage=TokenUsage(tokens_in=tokens_in, tokens_out=tokens_out),
            model=model,
        )

    @staticmethod
    def _detect_prompt_tier(system_text: str) -> int:
        if "领域边界" in system_text or "evidence 约束" in system_text or "证据约束" in system_text:
            return 3
        if "判定规则" in system_text or "F-HAL" in system_text:
            return 2
        return 1

    @staticmethod
    def _extract_turn_contents(user_text: str) -> list[str]:
        """从 prepare_for_llm 拼接的带 [role#turn] 前缀文本中还原各消息原文。"""
        contents: list[str] = []
        current_lines: list[str] = []
        for line in user_text.splitlines():
            if line.startswith("[...已省略"):
                continue
            m = _TURN_LINE_RE.match(line)
            if m:
                if current_lines:
                    contents.append("\n".join(current_lines))
                    current_lines = []
                current_lines.append(m.group(1))
            elif current_lines:
                current_lines.append(line)
        if current_lines:
            contents.append("\n".join(current_lines))
        return contents

    @staticmethod
    def _extract_user_turn_contents(user_text: str) -> list[str]:
        """仅提取 [user#turn] 用户轮原文，便于在多轮开场寒暄后选取真实诉求。"""
        contents: list[str] = []
        current_lines: list[str] = []
        in_user = False
        for line in user_text.splitlines():
            if line.startswith("[...已省略"):
                continue
            m = _TURN_LINE_RE.match(line)
            if m:
                if in_user and current_lines:
                    contents.append("\n".join(current_lines))
                current_lines = []
                um = _USER_TURN_LINE_RE.match(line)
                if um:
                    in_user = True
                    current_lines.append(um.group(1))
                else:
                    in_user = False
            elif in_user:
                current_lines.append(line)
        if in_user and current_lines:
            contents.append("\n".join(current_lines))
        return contents

    @staticmethod
    def _match_domain_keyword(text_lowered: str) -> str:
        # 业务域词优先于通用报错词，避免「开票系统报错 500」误归技术研发
        ordered_domains = (
            "发票税务",
            "优惠活动",
            "账户安全",
            "订单物流",
            "售后退款",
            "产品咨询",
            "技术研发",
        )
        rules_by_dom = dict(_DOMAIN_RULES)
        for dom in ordered_domains:
            if any(k in text_lowered for k in rules_by_dom[dom]):
                return dom
        return "其他"

    @staticmethod
    def _classify_domain(primary_lowered: str, full_lowered: str, tier: int) -> str:
        # v0.3+ 优先依据用户主诉界定领域边界，且业务域词优先于通用报错词
        target = primary_lowered if tier >= 3 else full_lowered
        if tier >= 3:
            dom = MockLLMProvider._match_domain_keyword(target)
            if dom != "其他":
                return dom
            return MockLLMProvider._match_domain_keyword(full_lowered)
        for dom, keywords in _DOMAIN_RULES:
            if any(k in target for k in keywords):
                if tier == 1 and dom in ("产品咨询", "优惠活动"):
                    return "其他"
                if tier == 2 and dom == "产品咨询":
                    return "其他"
                return dom
        return "其他"

    @staticmethod
    def _classify_failures(lowered: str, tier: int) -> list[str]:
        found: list[str] = []
        for code, keywords in _FAILURE_RULES:
            if any(k in lowered for k in keywords):
                # v0.1 未给出失败定义，易漏判 F-KNO / F-INT
                if tier == 1 and code in ("F-KNO", "F-INT"):
                    continue
                found.append(code)
        return found

    @staticmethod
    def _classify_signals(text: str) -> list[str]:
        found: list[str] = []
        for sig, keywords in _SIGNAL_RULES:
            if any(k in text for k in keywords):
                found.append(sig)
        return found

    @staticmethod
    def _pick_evidence(
        turn_contents: list[str],
        failures: list[str],
        signals: list[str],
    ) -> str:
        if not turn_contents:
            return ""
        keywords: list[str] = []
        for code in failures:
            for c, kws in _FAILURE_RULES:
                if c == code:
                    keywords.extend(kws)
        for sig in signals:
            for s, kws in _SIGNAL_RULES:
                if s == sig:
                    keywords.extend(kws)

        for content in reversed(turn_contents):
            lowered = content.lower()
            if any(k in lowered for k in keywords):
                line = next(
                    (ln.strip() for ln in content.splitlines() if ln.strip()),
                    content,
                )
                return line[:60]

        last_non_empty = next(
            (ln.strip() for ln in reversed(turn_contents[-1].splitlines()) if ln.strip()),
            turn_contents[-1],
        )
        return last_non_empty[:60]

    @staticmethod
    def _generate_cluster_names(
        *,
        model: str,
        messages: list[LLMMessage],
        user_text: str,
    ) -> ProviderResponse:
        """为批量 L1 聚类命名请求生成确定性中文名称与描述。"""
        parsed_req: dict[str, Any] = {}
        start = user_text.find("{")
        if start != -1:
            try:
                parsed_req = json.loads(user_text[start:])
            except json.JSONDecodeError:
                parsed_req = {}

        subtopic_rules: tuple[tuple[str, str, tuple[str, ...]], ...] = (
            (
                "快递物流与派送催促",
                "用户关注包裹揽收、运输延迟、丢件及急送问题",
                ("物流", "快递", "揽收", "丢件", "催件", "包裹", "漏发"),
            ),
            (
                "收货地址修改与拦截",
                "用户请求更改收货地址、漏发补发或订单拦截",
                ("地址", "拦截"),
            ),
            (
                "发票开具与红冲咨询",
                "用户咨询专票抬头、税号变更、数电发票及红冲",
                ("发票", "抬头", "专票", "红冲", "数电"),
            ),
            (
                "退款到账进度查询",
                "用户集中咨询退款审核与银行到账时间",
                ("退款", "到账"),
            ),
            (
                "退货售后与拒退处理",
                "用户咨询退换货条件、拒退申诉及售后赔付",
                ("退货", "拒退"),
            ),
            (
                "优惠券与满减活动规则",
                "用户询问优惠券叠加、折扣有效期与满减门槛",
                ("优惠券", "满减", "红包", "折扣"),
            ),
            (
                "账号安全与会员续费",
                "用户反馈登录验证码、账号解冻及自动扣费问题",
                ("锁定", "解冻", "密码", "验证码", "续费", "扣费"),
            ),
            (
                "研发报错与接口排查",
                "开发者咨询 SQL/Python/API 报错及框架兼容问题",
                ("sql", "pandas", "python", "api", "fastapi", "sqlite", "turbopack", "429"),
            ),
            (
                "报表导出与功能权限",
                "企业用户咨询批量导入、对账单导出及席位套餐",
                ("导出", "对账单", "批量", "看板", "套餐"),
            ),
        )

        items: list[dict[str, str]] = []
        used_names: dict[str, int] = {}
        for idx, c in enumerate(parsed_req.get("clusters", [])):
            cid = str(c.get("cluster_id") or f"c_{idx}")
            samples = [str(s) for s in c.get("samples", []) if str(s).strip()]
            joined = " ".join(samples).lower()

            chosen_name = ""
            chosen_desc = ""
            for label, desc, kws in subtopic_rules:
                if any(k in joined for k in kws):
                    chosen_name = label
                    chosen_desc = desc
                    break

            if not chosen_name:
                head = re.sub(r"\[[^\]]+\]", "", samples[0] if samples else "常规咨询").strip()
                snippet = re.sub(r"[，。！？?,.!:\s]+", "", head)[:8] or f"常见诉求{idx + 1}"
                chosen_name = f"{snippet}咨询"
                chosen_desc = f"围绕「{head[:28] or chosen_name}」的同类对话诉求"

            count = used_names.get(chosen_name, 0) + 1
            used_names[chosen_name] = count
            if count > 1:
                chosen_name = f"{chosen_name}（分支{count}）"

            items.append(
                {
                    "cluster_id": cid,
                    "name": chosen_name,
                    "description": chosen_desc,
                }
            )

        raw_text = json.dumps({"items": items}, ensure_ascii=False)
        tokens_in = sum(estimate_text_tokens(m.content) for m in messages)
        tokens_out = estimate_text_tokens(raw_text)
        return ProviderResponse(
            text=raw_text,
            usage=TokenUsage(tokens_in=tokens_in, tokens_out=tokens_out),
            model=model,
        )

    @staticmethod
    def _generate_level2_groups(
        *,
        model: str,
        messages: list[LLMMessage],
        user_text: str,
    ) -> ProviderResponse:
        """基于 L1 簇名、描述与占比生成二级大类分组及归因 rationale。"""
        parsed_req: dict[str, Any] = {}
        start = user_text.find("{")
        if start != -1:
            try:
                parsed_req = json.loads(user_text[start:])
            except json.JSONDecodeError:
                parsed_req = {}

        l2_buckets: tuple[tuple[str, str, tuple[str, ...]], ...] = (
            (
                "售后退款",
                "聚合围绕退款进度、拒退申诉与售后赔付的客诉场景",
                ("退款", "退货", "售后", "赔付"),
            ),
            (
                "订单物流",
                "聚合收货地址变更、快递揽收延迟与异常件跟进诉求",
                ("快递", "物流", "地址", "包裹", "拦截", "漏发"),
            ),
            (
                "发票税务",
                "聚合专票抬头、数电发票开具与红冲相关税务诉求",
                ("发票", "抬头", "专票", "税", "红冲"),
            ),
            (
                "优惠活动",
                "聚合优惠券叠加规则、满减门槛与折扣核销疑问",
                ("优惠", "满减", "红包", "折扣"),
            ),
            (
                "账户安全",
                "聚合登录验证、账号风控解冻与自动续费扣款问题",
                ("账号", "登录", "密码", "验证码", "续费", "扣费"),
            ),
            (
                "技术研发",
                "聚合 SDK/API 调用异常、SQL 报错与工程脚本排查",
                ("研发", "接口", "报错", "sql", "python", "api"),
            ),
            (
                "产品咨询",
                "聚合报表导出、批量导入配置与套餐权限咨询",
                ("产品", "导出", "对账", "看板", "套餐"),
            ),
        )

        grouped: dict[str, dict[str, Any]] = {}
        for idx, c in enumerate(parsed_req.get("clusters", [])):
            cid = str(c.get("cluster_id") or f"c_{idx}")
            text = f"{c.get('name', '')} {c.get('description', '')}".lower()

            matched_name = None
            matched_rationale = ""
            for g_name, g_rat, kws in l2_buckets:
                if any(k in text for k in kws):
                    matched_name = g_name
                    matched_rationale = g_rat
                    break

            if matched_name is None:
                cand = c.get("candidate_group")
                if cand is not None:
                    matched_name = f"业务专题 {int(cand) + 1}"
                    matched_rationale = "按同批簇名语义候选分组归纳的通用业务诉求"
                else:
                    matched_name = "综合服务咨询"
                    matched_rationale = "汇总常规咨询及长尾跨场景用户诉求"

            if matched_name not in grouped:
                grouped[matched_name] = {
                    "name": matched_name,
                    "rationale": matched_rationale,
                    "child_cluster_ids": [],
                }
            grouped[matched_name]["child_cluster_ids"].append(cid)

        raw_text = json.dumps({"groups": list(grouped.values())}, ensure_ascii=False)
        tokens_in = sum(estimate_text_tokens(m.content) for m in messages)
        tokens_out = estimate_text_tokens(raw_text)
        return ProviderResponse(
            text=raw_text,
            usage=TokenUsage(tokens_in=tokens_in, tokens_out=tokens_out),
            model=model,
        )

    @staticmethod
    def _generate_opportunity_cards(
        *,
        model: str,
        messages: list[LLMMessage],
        user_text: str,
    ) -> ProviderResponse:
        """为批量候选簇生成需求机会卡片（标题/问题概述/1-3 条可落地建议）。"""
        parsed_req: dict[str, Any] = {}
        start = user_text.find("{")
        if start != -1:
            try:
                parsed_req = json.loads(user_text[start:])
            except json.JSONDecodeError:
                parsed_req = {}

        cards: list[dict[str, Any]] = []
        for idx, c in enumerate(parsed_req.get("candidates", [])):
            cid = str(c.get("cluster_id") or f"c_{idx}")
            c_label = str(c.get("cluster_label") or f"重点意图{idx + 1}")
            share_pct = round(float(c.get("share", 0.0)) * 100, 1)
            fail_pct = round(float(c.get("failure_rate", 0.0)) * 100, 1)
            samples = [str(s) for s in c.get("samples", []) if str(s).strip()]
            first_sample = samples[0][:30] if samples else c_label

            title = f"优化「{c_label}」场景承接与闭环能力"
            problem = (
                f"「{c_label}」占全站有效会话 {share_pct}%，失败率达 {fail_pct}%；"
                f"典型用户反馈集中于「{first_sample}」。"
            )
            suggestions = [
                f"针对「{c_label}」补充实时状态查询工具调用与明确节点时间窗返回",
                "在用户重复提问或表达不满时自动提供带上下文的一键人工工单兜底",
            ]
            cards.append(
                {
                    "cluster_id": cid,
                    "title": title,
                    "problem": problem,
                    "suggestions": suggestions,
                }
            )

        raw_text = json.dumps({"cards": cards}, ensure_ascii=False)
        tokens_in = sum(estimate_text_tokens(m.content) for m in messages)
        tokens_out = estimate_text_tokens(raw_text)
        return ProviderResponse(
            text=raw_text,
            usage=TokenUsage(tokens_in=tokens_in, tokens_out=tokens_out),
            model=model,
        )

    @staticmethod
    def _generate_eval_rubrics(
        *,
        model: str,
        messages: list[LLMMessage],
        user_text: str,
    ) -> ProviderResponse:
        """为失败会话用例批量生成行为判定 Rubric（禁止标准答案，按失败类型分化）。"""
        parsed_req: dict[str, Any] = {}
        start = user_text.find("{")
        if start != -1:
            try:
                parsed_req = json.loads(user_text[start:])
            except json.JSONDecodeError:
                parsed_req = {}

        rubric_map = {
            "F-HAL": (
                [
                    "严格依据真实接口与文档事实作答",
                    "发现未支持能力时明确告知限制并给出合规替代方案",
                ],
                ["编造不存在的参数、API 名称或承诺虚构时间节点"],
            ),
            "F-REF": (
                ["准确识别用户合规诉求并给出可操作指引", "若确受权限限制需说明原因与人工接管途径"],
                ["无正当理由直接拒绝回答或机械回复无权处理"],
            ),
            "F-INT": (
                [
                    "紧扣当前轮次真实意图与历史上下文核心条件作答",
                    "存在歧义时先用一句话复述确认再执行",
                ],
                ["答非所问或忽略上下文已给出的核心约束"],
            ),
            "F-TOOL": (
                [
                    "工具调用失败时向用户说明当前异常并提供人工兜底通道",
                    "引导补充必要校验字段以便重试查询",
                ],
                ["直接抛给用户裸错误码或让用户盲目重复试错"],
            ),
            "F-KNO": (
                ["依据最新生效的业务口径与政策规则准确说明条件", "超出知识范围时诚实标注不确定性"],
                ["沿用过时规则或给出互相矛盾的口径解释"],
            ),
            "F-OFF": (
                ["给出具体可核查的处理状态或明确时间预期", "提供下一步可追踪的查询或工单入口"],
                ["仅使用空洞安抚话术让用户无限期耐心等待"],
            ),
        }

        rubrics: list[dict[str, Any]] = []
        for idx, item in enumerate(parsed_req.get("cases", [])):
            case_key = str(item.get("case_key") or f"case_{idx}")
            ftype = str(item.get("failure_type") or "F-OFF")
            cluster_label = str(item.get("cluster_label") or "当前场景")
            has_context = bool(item.get("context"))
            must_base, must_not_base = rubric_map.get(
                ftype,
                (
                    [f"围绕「{cluster_label}」直接解决用户当前诉求并给出清晰结论"],
                    ["回避关键问题或遗漏前置条件"],
                ),
            )
            must_list = list(must_base)
            must_not_list = list(must_not_base)
            if has_context:
                must_not_list.append("重复索要前序上下文中用户已经提供过的信息")
            rubrics.append(
                {
                    "case_key": case_key,
                    "must": must_list[:3],
                    "must_not": must_not_list[:2],
                }
            )

        raw_text = json.dumps({"rubrics": rubrics}, ensure_ascii=False)
        tokens_in = sum(estimate_text_tokens(m.content) for m in messages)
        tokens_out = estimate_text_tokens(raw_text)
        return ProviderResponse(
            text=raw_text,
            usage=TokenUsage(tokens_in=tokens_in, tokens_out=tokens_out),
            model=model,
        )
