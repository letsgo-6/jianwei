"""证据子串校验与偏移定位测试（含 10 条非原文捏造对角线用例）。"""

from dataclasses import dataclass

import pytest

from app.analysis.evidence import locate_evidence


@dataclass
class _Msg:
    id: str
    content: str
    turn: int


def test_locate_evidence_exact_and_normalized() -> None:
    msgs = [
        _Msg(id="m1", content="我的退款三天了还没动静，能帮我查一下吗？", turn=1),
        _Msg(id="m2", content="您的订单   正在处理中，请耐心等待！", turn=2),
    ]

    exact = locate_evidence(msgs, "三天了还没动静")
    assert exact.valid is True
    assert exact.message_id == "m1"
    assert msgs[0].content[exact.start : exact.end] == "三天了还没动静"

    # 全半角标点与连续空白归一化匹配后，仍应映射回原消息精确切片
    norm = locate_evidence(msgs, "正在处理中, 请耐心等待!")
    assert norm.valid is True
    assert norm.message_id == "m2"
    assert msgs[1].content[norm.start : norm.end] == "正在处理中，请耐心等待！"


@pytest.mark.parametrize(
    "fabricated_quote",
    [
        "",
        "a",
        "用户询问为什么没有按时退款",
        "客服态度非常敷衍且未解决问题",
        "模型编造了一个不存在的参数 smart_merge",
        "三天了还没到账请帮我处理",
        "您的订单将在明天上午十点退回",
        "系统返回 502 错误导致查询失败",
        "请直接联系人工客服处理此工单",
        "完全不在原文中的一段总结性评价",
    ],
)
def test_10_fabricated_evidences_marked_invalid(fabricated_quote: str) -> None:
    msgs = [
        _Msg(id="m1", content="我的退款三天了还没动静，能帮我查一下吗？", turn=1),
        _Msg(id="m2", content="您的订单正在处理中，请耐心等待。", turn=2),
    ]
    loc = locate_evidence(msgs, fabricated_quote)
    assert loc.valid is False
    assert loc.message_id is None
    assert loc.start is None
    assert loc.end is None
