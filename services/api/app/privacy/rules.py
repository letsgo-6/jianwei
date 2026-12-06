"""脱敏规则注册表、格式校验器（GB11643 / Luhn / 手机号 / 地址）与自定义正则校验。"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from app.schemas.privacy import RedactionRuleConfig

ValidatorFn = Callable[[str], bool]

_VALID_PROVINCE_CODES = {
    11, 12, 13, 14, 15,
    21, 22, 23,
    31, 32, 33, 34, 35, 36, 37,
    41, 42, 43, 44, 45, 46,
    50, 51, 52, 53, 54,
    61, 62, 63, 64, 65,
    71, 81, 82,
}
_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK_CODES = ("1", "0", "X", "9", "8", "7", "6", "5", "4", "3", "2")

_ADMIN_KEYWORDS = ("省", "市", "自治区", "区", "县")
_STREET_KEYWORDS = ("大道", "路", "街", "道", "巷", "弄", "小区", "村", "号", "栋", "单元", "室")


def is_valid_cn_id_card(candidate: str) -> bool:
    """校验 18 位中国居民身份证号（地区码 + 出生日期 + GB11643 校验位）。"""
    code = candidate.strip().upper()
    if len(code) != 18 or not code[:17].isdigit():
        return False
    if int(code[:2]) not in _VALID_PROVINCE_CODES:
        return False
    try:
        year = int(code[6:10])
        month = int(code[10:12])
        day = int(code[12:14])
        if not (1900 <= year <= 2030):
            return False
        date(year, month, day)
    except ValueError:
        return False

    checksum = sum(int(code[i]) * _ID_WEIGHTS[i] for i in range(17)) % 11
    return code[17] == _ID_CHECK_CODES[checksum]


def is_valid_luhn(candidate: str) -> bool:
    """校验银行卡号（16–19 位、常见卡 BIN 首数字 3/4/5/6、非全重复且通过 Luhn 算法）。"""
    digits = re.sub(r"[\s-]", "", candidate)
    if not digits.isdigit() or not (16 <= len(digits) <= 19):
        return False
    if digits[0] not in ("3", "4", "5", "6"):
        return False
    if len(set(digits)) == 1:
        return False

    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def is_valid_cn_phone(candidate: str) -> bool:
    """校验中国大陆手机号（允许 +86/86 前缀及空格分隔）。"""
    cleaned = re.sub(r"[\s-]", "", candidate)
    if cleaned.startswith("+86"):
        cleaned = cleaned[3:]
    elif cleaned.startswith("86") and len(cleaned) == 13:
        cleaned = cleaned[2:]
    return bool(re.fullmatch(r"1[3-9]\d{9}", cleaned))


def is_valid_cn_address(candidate: str) -> bool:
    """校验中文详细住址片段（需含行政区划与道路/门牌关键词且长度 ≥ 8）。"""
    text = candidate.strip()
    if len(text) < 8:
        return False
    has_admin = any(k in text for k in _ADMIN_KEYWORDS)
    has_street = any(k in text for k in _STREET_KEYWORDS)
    return has_admin and has_street


BUILTIN_VALIDATORS: dict[str, ValidatorFn] = {
    "id_card_cn": is_valid_cn_id_card,
    "bank_card": is_valid_luhn,
    "phone_cn": is_valid_cn_phone,
    "address_cn": is_valid_cn_address,
}

_BUILTIN_RULES: tuple[RedactionRuleConfig, ...] = (
    RedactionRuleConfig(
        id="id_card_cn",
        name="身份证号",
        regex=(
            r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
            r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
        ),
        placeholder="[身份证号]",
        enabled=True,
        order=10,
        builtin=True,
    ),
    RedactionRuleConfig(
        id="bank_card",
        name="银行卡号",
        regex=r"(?<!\d)(?:[3456]\d{3}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}(?:[\s-]?\d{1,3})?)(?!\d)",
        placeholder="[银行卡号]",
        enabled=True,
        order=20,
        builtin=True,
    ),
    RedactionRuleConfig(
        id="phone_cn",
        name="手机号",
        regex=r"(?<!\d)(?:\+?86[\s-]?)?1[3-9]\d{9}(?!\d)",
        placeholder="[手机号]",
        enabled=True,
        order=30,
        builtin=True,
    ),
    RedactionRuleConfig(
        id="email",
        name="邮箱",
        regex=(
            r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@"
            r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9._%+-])"
        ),
        placeholder="[邮箱]",
        enabled=True,
        order=40,
        builtin=True,
    ),
    RedactionRuleConfig(
        id="address_cn",
        name="住址",
        regex=(
            r"(?:[\u4e00-\u9fa5]{2,6}(?:省|自治区|市|区|县)){1,3}"
            r"[\u4e00-\u9fa5A-Za-z0-9]{1,12}(?:大道|路|街|道|巷|弄|小区|村)"
            r"(?:(?:[\u4e00-\u9fa5]{0,4}[A-Za-z0-9\-]{1,10}"
            r"(?:号楼|号院|号|栋|幢|座|单元|室|楼|层)){1,4})?"
        ),
        placeholder="[地址]",
        enabled=False,
        order=50,
        builtin=True,
        warning="可能误伤普通地名，默认关闭，开启前建议先预览",
    ),
)

# 自定义正则安全验证用的 100 条内置样本（包含常见文本与边界字符）
_BENCHMARK_TEXTS: tuple[str, ...] = tuple(
    [
        "员工工号 EMP001234 已提交退款工单，请联系 13800138000。",
        "内部单号 ORD-20261101-0098，邮箱 ops@example.com。",
        "北京市朝阳区建国路88号3单元501室，收件人已确认。",
        "请核对账号 u_991827 与 API Key sk-test1234567890。",
        "普通咨询对话，无任何敏感编号。",
    ]
    * 20
)


@dataclass(slots=True)
class CompiledRule:
    """编译后的可执行脱敏规则。"""

    config: RedactionRuleConfig
    pattern: re.Pattern[str]
    validator: ValidatorFn | None = None


def default_redaction_rules() -> list[RedactionRuleConfig]:
    """返回内置 5 条默认脱敏规则的深拷贝列表。"""
    return [rule.model_copy() for rule in _BUILTIN_RULES]


def compile_rules(configs: Iterable[RedactionRuleConfig]) -> list[CompiledRule]:
    """按 order 升序编译脱敏规则，保证长模式优先于短模式。"""
    sorted_configs = sorted(configs, key=lambda r: (r.order, r.id))
    compiled: list[CompiledRule] = []
    for cfg in sorted_configs:
        pattern = re.compile(cfg.regex)
        validator = BUILTIN_VALIDATORS.get(cfg.id) if cfg.builtin else None
        compiled.append(CompiledRule(config=cfg, pattern=pattern, validator=validator))
    return compiled


def validate_custom_regex(
    pattern_str: str,
    sample_texts: Iterable[str] | None = None,
) -> tuple[bool, int, list[str], str | None]:
    """校验自定义正则：编译通过、禁止匹配空串，并在 100 条样本上跑通不异常。"""
    if not pattern_str or not pattern_str.strip():
        return False, 0, [], "正则表达式不能为空"
    try:
        compiled = re.compile(pattern_str)
    except re.error as exc:
        return False, 0, [], f"正则表达式语法错误：{exc}"

    if compiled.search("") is not None:
        return False, 0, [], "正则表达式不能匹配空字符串，请收窄匹配条件"

    texts = list(sample_texts) if sample_texts is not None else list(_BENCHMARK_TEXTS)
    hit_count = 0
    matches: list[str] = []
    try:
        for text in texts:
            for m in compiled.finditer(text):
                matched = m.group(0)
                if not matched:
                    continue
                hit_count += 1
                if len(matches) < 5 and matched not in matches:
                    matches.append(matched)
    except Exception as exc:
        return False, 0, [], f"正则执行异常：{exc}"

    return True, hit_count, matches, None
