"""脱敏规则注册表、格式校验器（GB11643 / Luhn / 手机号 / 地址）与自定义正则校验。"""

import json
import re
import re._parser as sre_parse
import subprocess
import sys
import time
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


_MAX_CUSTOM_REGEX_LEN = 512
_SAFE_REGEX_CACHE: set[str] = set()
_REDOS_PROBE_TEXTS: tuple[str, ...] = (
    "a" * 36 + "!",
    "0" * 36 + "!",
    "a1_" * 20 + "@!",
    "中" * 36 + "!",
)
_BUILTIN_REGEX_SET: frozenset[str] = frozenset(r.regex for r in _BUILTIN_RULES)


def _node_has_repeat(node: object) -> bool:
    if not isinstance(node, tuple) or len(node) < 2:
        return False
    op, av = node[0], node[1]
    if op in (sre_parse.MAX_REPEAT, sre_parse.MIN_REPEAT):
        if isinstance(av, tuple) and len(av) == 3 and av[1] > 1:
            return True
    if op == sre_parse.SUBPATTERN and isinstance(av, tuple) and len(av) >= 4:
        return any(_node_has_repeat(child) for child in av[3])
    if op == sre_parse.BRANCH and isinstance(av, tuple) and len(av) >= 2:
        return any(_node_has_repeat(child) for branch in av[1] for child in branch)
    if op == sre_parse.ASSERT or op == sre_parse.ASSERT_NOT:
        if isinstance(av, tuple) and len(av) >= 2:
            return any(_node_has_repeat(child) for child in av[1])
    return False


def _node_has_branch(node: object) -> bool:
    if not isinstance(node, tuple) or len(node) < 2:
        return False
    op, av = node[0], node[1]
    if op == sre_parse.BRANCH:
        return True
    if op == sre_parse.SUBPATTERN and isinstance(av, tuple) and len(av) >= 4:
        return any(_node_has_branch(child) for child in av[3])
    if op in (sre_parse.MAX_REPEAT, sre_parse.MIN_REPEAT):
        if isinstance(av, tuple) and len(av) == 3:
            return any(_node_has_branch(child) for child in av[2])
    return False


def _has_redos_ast(pattern_str: str) -> bool:
    """基于标准库 re._parser 语法树检测高危嵌套量词与重复分支结构。"""
    try:
        parsed = sre_parse.parse(pattern_str)
    except Exception:
        return False

    def _walk(items: Iterable[object], inside_repeat: bool) -> bool:
        for item in items:
            if not isinstance(item, tuple) or len(item) < 2:
                continue
            op, av = item[0], item[1]
            if op in (sre_parse.MAX_REPEAT, sre_parse.MIN_REPEAT):
                if isinstance(av, tuple) and len(av) == 3:
                    _min_r, max_r, sub = av
                    is_unbounded_or_multi = max_r > 1
                    if inside_repeat and is_unbounded_or_multi:
                        return True
                    if is_unbounded_or_multi:
                        if any(_node_has_repeat(c) or _node_has_branch(c) for c in sub):
                            return True
                    if _walk(sub, inside_repeat or is_unbounded_or_multi):
                        return True
            elif op == sre_parse.SUBPATTERN and isinstance(av, tuple) and len(av) >= 4:
                if _walk(av[3], inside_repeat):
                    return True
            elif op == sre_parse.BRANCH and isinstance(av, tuple) and len(av) >= 2:
                for branch in av[1]:
                    if _walk(branch, inside_repeat):
                        return True
            elif op in (sre_parse.ASSERT, sre_parse.ASSERT_NOT):
                if isinstance(av, tuple) and len(av) >= 2 and _walk(av[1], inside_repeat):
                    return True
        return False

    return _walk(parsed, False)


def _probe_regex_in_subprocess(pattern_str: str, texts: list[str]) -> tuple[bool, str | None]:
    """在独立子进程中以 0.6s 硬超时执行对抗样本 + 真实样本耗时检测，防主线程挂死。"""
    probe_script = (
        "import json, re, sys, time; "
        "payload = json.load(sys.stdin); "
        "pat = re.compile(payload['pattern']); "
        "t0 = time.perf_counter(); "
        "[list(pat.finditer(t)) for t in payload['texts']]; "
        "dt = (time.perf_counter() - t0) * 1000.0; "
        "print(f'{dt:.2f}')"
    )
    probe_inputs = list(_REDOS_PROBE_TEXTS) + texts[:200]
    try:
        proc = subprocess.run(
            [sys.executable, "-c", probe_script],
            input=json.dumps({"pattern": pattern_str, "texts": probe_inputs}),
            capture_output=True,
            text=True,
            timeout=0.6,
        )
    except subprocess.TimeoutExpired:
        return False, "正则表达式执行超时（疑似存在 ReDoS 回溯风险），请收窄量词或改写规则"
    if proc.returncode != 0:
        return False, f"正则安全探针执行失败：{proc.stderr.strip()[:120]}"
    try:
        elapsed_ms = float(proc.stdout.strip())
    except ValueError:
        return True, None
    if elapsed_ms > 150.0:
        return False, f"正则表达式匹配耗时过长（{elapsed_ms:.0f}ms > 150ms），请简化量词"
    return True, None


def validate_custom_regex(
    pattern_str: str,
    sample_texts: Iterable[str] | None = None,
) -> tuple[bool, int, list[str], str | None]:
    """校验自定义正则：语法、非空匹配、AST 防 ReDoS、子进程超时探针及样本命中统计。"""
    if not pattern_str or not pattern_str.strip():
        return False, 0, [], "正则表达式不能为空"
    if len(pattern_str) > _MAX_CUSTOM_REGEX_LEN:
        return False, 0, [], f"正则表达式长度超过上限（{_MAX_CUSTOM_REGEX_LEN} 字符）"
    try:
        compiled = re.compile(pattern_str)
    except re.error as exc:
        return False, 0, [], f"正则表达式语法错误：{exc}"

    if compiled.search("") is not None:
        return False, 0, [], "正则表达式不能匹配空字符串，请收窄匹配条件"

    is_builtin = pattern_str in _BUILTIN_REGEX_SET
    if not is_builtin and _has_redos_ast(pattern_str):
        return (
            False,
            0,
            [],
            "正则表达式存在灾难性回溯（ReDoS）风险，请避免嵌套量词或重复交替分支",
        )

    texts = list(sample_texts) if sample_texts is not None else list(_BENCHMARK_TEXTS)
    if not is_builtin and pattern_str not in _SAFE_REGEX_CACHE:
        safe, probe_err = _probe_regex_in_subprocess(pattern_str, texts)
        if not safe:
            return False, 0, [], probe_err
        if len(_SAFE_REGEX_CACHE) >= 256:
            _SAFE_REGEX_CACHE.clear()
        _SAFE_REGEX_CACHE.add(pattern_str)

    hit_count = 0
    matches: list[str] = []
    t_start = time.perf_counter()
    try:
        for text in texts:
            for m in compiled.finditer(text):
                matched = m.group(0)
                if not matched:
                    continue
                hit_count += 1
                if len(matches) < 5 and matched not in matches:
                    matches.append(matched)
            if (time.perf_counter() - t_start) > 0.5:
                return False, 0, [], "正则表达式匹配超时，请简化规则"
    except Exception as exc:
        return False, 0, [], f"正则执行异常：{exc}"

    return True, hit_count, matches, None
