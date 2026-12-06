"""隐私脱敏执行器与命中统计累加器。"""

import re
from collections.abc import Iterable

from app.privacy.rules import CompiledRule, compile_rules, default_redaction_rules
from app.schemas.privacy import RedactionRuleConfig, RedactionRuleHit


class Redactor:
    """基于有序规则集执行文本脱敏与全规则命中统计。"""

    def __init__(self, rules: Iterable[RedactionRuleConfig] | None = None) -> None:
        self.configs: list[RedactionRuleConfig] = (
            [r.model_copy() for r in rules] if rules is not None else default_redaction_rules()
        )
        self.compiled_rules: list[CompiledRule] = compile_rules(self.configs)

    def redact_text(self, text: str) -> tuple[str, dict[str, int]]:
        """对单段文本执行全部已启用规则，返回 (脱敏文本, 各规则命中次数)。"""
        if not text:
            return text, {}

        result = text
        hits: dict[str, int] = {}

        for item in self.compiled_rules:
            if not item.config.enabled:
                continue

            rule_hits = 0

            def _replace(match: re.Match[str], rule: CompiledRule = item) -> str:
                nonlocal rule_hits
                matched_text = match.group(0)
                if rule.validator is not None and not rule.validator(matched_text):
                    return matched_text
                rule_hits += 1
                return rule.config.placeholder

            result = item.pattern.sub(_replace, result)
            if rule_hits > 0:
                hits[item.config.id] = rule_hits

        return result, hits

    def count_all_rule_hits(self, text: str) -> dict[str, int]:
        """统计所有规则（含当前关闭项）在文本中的命中数，用于预览页提示。"""
        if not text:
            return {}
        counts: dict[str, int] = {}
        for item in self.compiled_rules:
            matched = 0
            for m in item.pattern.finditer(text):
                token = m.group(0)
                if item.validator is not None and not item.validator(token):
                    continue
                matched += 1
            if matched > 0:
                counts[item.config.id] = matched
        return counts


class StatefulRedactor:
    """供 commit 入库流式调用的有状态脱敏器，实现 MessageTransformer 协议。"""

    def __init__(self, rules: Iterable[RedactionRuleConfig] | None = None) -> None:
        self.redactor = Redactor(rules)
        self.hit_counts: dict[str, int] = {
            item.config.id: 0 for item in self.redactor.compiled_rules if item.config.enabled
        }

    def __call__(self, text: str) -> str:
        redacted, hits = self.redactor.redact_text(text)
        for rule_id, count in hits.items():
            self.hit_counts[rule_id] = self.hit_counts.get(rule_id, 0) + count
        return redacted

    def stats(self) -> list[RedactionRuleHit]:
        """输出与规则顺序一致的脱敏统计列表。"""
        out: list[RedactionRuleHit] = []
        for item in self.redactor.compiled_rules:
            cfg = item.config
            out.append(
                RedactionRuleHit(
                    rule_id=cfg.id,
                    name=cfg.name,
                    placeholder=cfg.placeholder,
                    enabled=cfg.enabled,
                    hit_count=self.hit_counts.get(cfg.id, 0),
                    warning=cfg.warning,
                )
            )
        return out
