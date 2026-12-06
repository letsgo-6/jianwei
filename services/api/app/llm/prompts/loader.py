"""从 prompts/ 加载带 frontmatter 与文件哈希指纹的版本化 Prompt。"""

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.errors import AppError

_PROMPTS_ROOT = Path(__file__).resolve().parents[3] / "prompts"


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    """版本化 Prompt 模板。"""

    task: str
    version: str
    file_hash: str
    full_version: str
    schema_ref: str
    changed_note: str
    body: str


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    lines = raw.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}, raw.strip()

    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, raw.strip()

    meta: dict[str, str] = {}
    for line in lines[1:end_idx]:
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"').strip("'")

    body = "\n".join(lines[end_idx + 1 :]).strip()
    return meta, body


@lru_cache(maxsize=32)
def load_prompt(task: str, version: str) -> PromptTemplate:
    """加载指定 task 与 version（如 label / v0.3）的 Prompt 并计算内容指纹。"""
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
    meta, body = _parse_frontmatter(raw)
    ver = meta.get("version") or clean_ver
    return PromptTemplate(
        task=task,
        version=ver,
        file_hash=file_hash,
        full_version=f"{ver}@{file_hash}",
        schema_ref=meta.get("schema_ref", "LabelOutput"),
        changed_note=meta.get("changed_note", ""),
        body=body,
    )
