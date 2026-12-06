# ADR-0003：LLM Gateway 四级结构化降级、双重限流与持久化缓存

- **状态**：已采纳
- **日期**：2026-12-02

## 背景与约束
不同大模型与兼容网关对 `json_schema` Strict Mode 支持度不一，直接依赖原生 JSON Schema 容易在批量长任务中途报错中断；同时万条级分析必须可控成本与重试开销。

## 决策
所有模型调用统一经过 `llm/gateway.py::LLMGateway`：
1. **四级结构化降级链**：依次尝试 Tier 1（`response_format=json_schema`）→ Tier 2（`json_object` + Pydantic 校验）→ Tier 3（正则提取 JSON 块修复）→ Tier 4（带错误诊断提示二次修复重试）；仍失败则记单条 `invalid`，绝不阻塞剩余任务。
2. **SQLite 缓存与预算守卫**：以 `(provider, model, prompt_version, input_hash)` 为键复用结果；按 `Job.budget_cap` 实时累加估算与实际费用，超预算自动暂停在当前阶段等待人工续跑。
3. **离线确定性 Mock Provider**：`MockLLMProvider` 针对所有 Prompt 与 Schema 提供离线确定性结构化输出，使测试、CI 与 `seed_demo.py` 无需外网即可全链路回归。

## 后果与取舍
- **优点**：极大提升任务在复杂长文本、弱结构模型下的完成率与成本可预测性。
- **权衡**：单条极端解析失败容忍为 `invalid` 跳过并在概览页数据质量区向用户显式透出。
