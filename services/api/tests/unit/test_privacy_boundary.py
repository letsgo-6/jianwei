"""三层隐私边界门禁测试：prepare_for_llm 唯一出口、AST 网络扫描、import-linter 拦截。"""

import ast
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.privacy.boundary import assert_no_unredacted_pii, prepare_for_llm

_API_ROOT = Path(__file__).resolve().parents[2]
_APP_ROOT = _API_ROOT / "app"
_FORBIDDEN_HTTP_LIBS = {"httpx", "requests", "aiohttp", "urllib.request"}


@dataclass
class _StubMsg:
    role: str
    content: str
    turn: int
    redacted_at: datetime | None


def test_prepare_for_llm_rejects_unredacted_message() -> None:
    msgs = [
        _StubMsg(role="user", content="13800138000", turn=1, redacted_at=None),
    ]
    with pytest.raises(AppError) as exc_info:
        prepare_for_llm(msgs, conversation_id="c_test1")
    assert exc_info.value.code == "E_PRIVACY_UNREDACTED"


def test_prepare_for_llm_truncates_head2_tail3_and_detects_leak() -> None:
    now = datetime.now(UTC)
    msgs = [
        _StubMsg(
            role="user" if i % 2 == 1 else "assistant",
            content=f"第{i}轮内容",
            turn=i,
            redacted_at=now,
        )
        for i in range(1, 11)
    ]
    prepared = prepare_for_llm(msgs, conversation_id="c_long")
    assert prepared.truncated is True
    assert prepared.original_turns == 10
    assert prepared.kept_turns == 5
    assert "[...已省略 5 轮...]" in prepared.text
    assert "[user#1]" in prepared.text
    assert "[assistant#10]" in prepared.text
    assert "[user#5]" not in prepared.text

    with pytest.raises(AppError) as leak_exc:
        assert_no_unredacted_pii("泄露手机号 13800138000")
    assert leak_exc.value.code == "E_PRIVACY_LEAK_DETECTED"


def test_no_unauthorized_http_client_imports_outside_llm_gateway() -> None:
    """AST 扫描仓库内所有 app 代码，确认除 llm/gateway 与 llm/providers 外无 HTTP 客户端导入。"""
    violations: list[str] = []
    for py_file in _APP_ROOT.rglob("*.py"):
        rel = py_file.relative_to(_APP_ROOT).as_posix()
        if rel == "llm/gateway.py" or rel.startswith("llm/providers/"):
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in _FORBIDDEN_HTTP_LIBS or alias.name.split(".")[0] in {
                        "httpx",
                        "requests",
                        "aiohttp",
                    }:
                        violations.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module in _FORBIDDEN_HTTP_LIBS or node.module.split(".")[0] in {
                    "httpx",
                    "requests",
                    "aiohttp",
                }:
                    violations.append(f"{rel}: from {node.module} import ...")

    assert violations == [], f"发现越权 HTTP 客户端导入：{violations}"


def test_import_linter_blocks_analysis_importing_gateway() -> None:
    """B2 验收：故意在 analysis/ 中 import llm.gateway 时，import-linter 必须拦截失败。"""
    probe_file = _APP_ROOT / "analysis" / "_probe_gateway_violation.py"
    exe_dir = Path(sys.executable).parent
    lint_bin = exe_dir / ("lint-imports.exe" if sys.platform == "win32" else "lint-imports")
    assert lint_bin.is_file(), f"未找到 lint-imports: {lint_bin}"

    try:
        probe_file.write_text("from app.llm import gateway  # noqa: F401\n", encoding="utf-8")
        proc = subprocess.run(
            [str(lint_bin)],
            cwd=str(_API_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode != 0, "import-linter 未能拦截 analysis -> llm.gateway 违规导入"
        assert "gateway-strict-boundary" in proc.stdout or "BROKEN" in proc.stdout
    finally:
        probe_file.unlink(missing_ok=True)
