"""脱敏规则召回率/精确率门禁测试（100 条 PII 样本：Recall ≥ 95%, Precision ≥ 90%）。"""

import json
from pathlib import Path

from app.privacy.redactor import Redactor
from app.privacy.rules import default_redaction_rules, validate_custom_regex

_FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "pii" / "pii_100.jsonl"


def _evaluate_rules(include_address: bool) -> tuple[float, float]:
    rules = default_redaction_rules()
    if include_address:
        for r in rules:
            if r.id == "address_cn":
                r.enabled = True
    redactor = Redactor(rules)
    placeholder_by_type = {r.id: r.placeholder for r in rules}

    tp = 0
    fp = 0
    fn = 0

    for line in _FIXTURE_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        text: str = item["text"]
        entities = [
            e
            for e in item["entities"]
            if include_address or e["type"] != "address_cn"
        ]
        redacted, hits = redactor.redact_text(text)

        expected_counts: dict[str, int] = {}
        for ent in entities:
            etype = ent["type"]
            expected_counts[etype] = expected_counts.get(etype, 0) + 1
            if ent["value"] in redacted or placeholder_by_type[etype] not in redacted:
                fn += 1
            else:
                tp += 1

        for rule_id, hit_count in hits.items():
            exp = expected_counts.get(rule_id, 0)
            if hit_count > exp:
                fp += hit_count - exp

    recall = tp / (tp + fn) if (tp + fn) else 1.0
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    return recall, precision


def test_pii_100_recall_and_precision_gate() -> None:
    core_recall, core_precision = _evaluate_rules(include_address=False)
    assert core_recall >= 0.95, f"核心规则召回率 {core_recall:.2%} 低于 95%"
    assert core_precision >= 0.90, f"核心规则精确率 {core_precision:.2%} 低于 90%"

    full_recall, full_precision = _evaluate_rules(include_address=True)
    assert full_recall >= 0.95, f"全开启规则召回率 {full_recall:.2%} 低于 95%"
    assert full_precision >= 0.90, f"全开启规则精确率 {full_precision:.2%} 低于 90%"


def test_long_pattern_precedence_no_partial_phone_split() -> None:
    redactor = Redactor()
    # 18 位身份证末尾含 11 位数字特征时，不得被拆成 [手机号]
    text = "身份证号 110101199001011237 与银行卡 6222021000000005。"
    redacted, hits = redactor.redact_text(text)
    assert "[手机号]" not in redacted
    assert "[身份证号]" in redacted
    assert "[银行卡号]" in redacted
    assert hits.get("id_card_cn") == 1
    assert hits.get("bank_card") == 1


def test_address_default_disabled_and_preview_count() -> None:
    rules = default_redaction_rules()
    addr_rule = next(r for r in rules if r.id == "address_cn")
    assert addr_rule.enabled is False

    redactor = Redactor(rules)
    text = "请寄到北京市朝阳区建国路88号。"
    redacted, hits = redactor.redact_text(text)
    assert redacted == text
    assert hits == {}

    potential = redactor.count_all_rule_hits(text)
    assert potential.get("address_cn") == 1


def test_validate_custom_regex_rejects_bad_patterns() -> None:
    ok_empty, _, _, _ = validate_custom_regex("")
    assert ok_empty is False

    ok_bad, _, _, _ = validate_custom_regex("[unclosed")
    assert ok_bad is False

    ok_zero_len, _, _, _ = validate_custom_regex("a*")
    assert ok_zero_len is False

    ok_good, hits, samples, err = validate_custom_regex(r"\bEMP\d{6}\b")
    assert ok_good is True
    assert err is None
    assert hits == 20
    assert "EMP001234" in samples
