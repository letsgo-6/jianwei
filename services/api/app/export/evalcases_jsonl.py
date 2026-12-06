"""B7 回归评测集 JSONL（PRD 附录 C）与 promptfoo.yaml 示例导出器。"""

import json
from collections.abc import Sequence

from app.schemas.evalcases import EvalCaseRead


def format_rubric_text(must: Sequence[str], must_not: Sequence[str]) -> str:
    """将结构化 must / must_not 列表格式化为单串行为判定 Rubric。"""
    parts: list[str] = []
    must_clean = [m.strip().rstrip("；。") for m in must if m.strip()]
    must_not_clean = [m.strip().rstrip("；。") for m in must_not if m.strip()]
    if must_clean:
        parts.append("必须做到：" + "；".join(must_clean))
    if must_not_clean:
        parts.append("不得做到：" + "；".join(must_not_clean))
    return "；".join(parts) if parts else "准确回应用户核心诉求并避免误导"


def render_evalcases_jsonl(cases: Sequence[EvalCaseRead]) -> str:
    """按 01_开发架构_见微.md §10.4（PRD 附录 C）导出 7 字段 JSONL。"""
    lines: list[str] = []
    for case in cases:
        context_texts = [
            ctx.content.strip()
            for ctx in case.context
            if ctx.role == "user" and ctx.content.strip()
        ]
        row = {
            "id": case.id,
            "input": case.input,
            "context": context_texts,
            "rubric": format_rubric_text(case.rubric.must, case.rubric.must_not),
            "source_conversation_id": case.source_conversation_id,
            "failure_type": case.failure_type,
            "cluster": case.cluster_label,
        }
        lines.append(json.dumps(row, ensure_ascii=False))
    return ("\n".join(lines) + "\n") if lines else ""


def render_promptfoo_yaml(*, job_id: str, job_name: str, jsonl_filename: str) -> str:
    """生成可直接配合导出的 JSONL 执行 `promptfoo eval` 的配置示例。"""
    safe_desc = job_name.replace('"', "'").replace("\n", " ")
    return (
        "# 见微（Jianwei）回归评测集 · promptfoo 配置示例\n"
        f"# 任务编号：{job_id}\n"
        "# 使用方法：将本文件与导出的 JSONL 文件置于同目录，配置模型 Key 后运行：\n"
        f"#   npx promptfoo eval -c evalcases_{job_id}.promptfoo.yaml\n\n"
        f'description: "见微回归评测 · {safe_desc}"\n\n'
        "prompts:\n"
        '  - |\n'
        "    {{#if context}}前序用户问题：\n"
        "    {{#each context}}- {{this}}\n"
        "    {{/each}}\n"
        "    {{/if}}用户当前问题：{{input}}\n\n"
        "providers:\n"
        "  - id: openai:gpt-4o-mini\n"
        "    config:\n"
        "      temperature: 0.2\n\n"
        "defaultTest:\n"
        "  assert:\n"
        "    - type: llm-rubric\n"
        '      value: "{{rubric}}"\n\n'
        "tests:\n"
        f"  - file://{jsonl_filename}\n"
    )
