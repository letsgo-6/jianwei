# 更新日志（CHANGELOG）

记录「见微（Jianwei）」的重要版本迭代、工程修复、性能优化与真机评测结论。

---

## [v0.3.0] - 2026-12-26

基于 AI 产品经理 UX/UI 全量审判报告完成 4 个批次修复、纸面报告 UI 精修与离线构建加固（主提交 `f090976`）。

### 1. 数据公信力与 `v0.5` 示例报告重建
- **排除噪声桶进入机会排序**：`_run_score_stage` 默认过滤 `is_outlier`、`is_other` 与已排除簇，禁止其占据 Top 15 机会卡，并在 `/opportunities` 底部提供未归类长尾失败引导。
- **小样本跨领域错聚修复**：`local_fast` 向量路径融合已打标 `domain` 子空间（32 维）与文本子空间（224 维），消除发票与退款等跨领域对话在小样本下混簇。
- **示例报告升级**：`seed_demo.py` 的 `prompt_version` 升级至 `v0.5` 并重建 `demo`（6 个 L2 大类、12 个 L1 簇、9 张领域 100% 自洽机会卡、`#1` 聚焦「优化『发票开具与红冲咨询』场景承接与闭环能力」）。

### 2. 已入库数据二次分析闭环与叠加层可逆
- **免重传二次发起分析**：工作台 `/` 页头补齐「开始新分析」，`/` 与 `/datasets` 数据集表增加「发起分析」行操作，弹出 `StartAnalysisDrawer`（复用 `estimateJob` + `createJob`，支持选已有数据集、分析模板、Prompt 版本与预算上限）。
- **入库计数回填与草稿防呆**：后端 `GET /api/datasets` 新增 `committed_conversations` 聚合回填（`row_total == 0` 且存在已落库会话时自动回填）；抽屉过滤未入库草稿并在 `/` 与 `/datasets` 展示「待入库草稿 / 去入库」引导。
- **意图叠加层撤销恢复与机会卡联动**：新增 `DELETE /api/jobs/{job_id}/clusters/overrides/{override_id}`（删除后重算物化 `cluster_stats` 并保留 `demo` `403` 只读护栏）；`/map` 新增「已调整记录 / 已排除簇」可展开恢复抽屉与底部撤销 Toast；`/opportunities` 联动过滤已排除簇并标注已合并簇。

### 3. AI PM 信息架构、评测中心三页签与全局快捷键
- **工作台聚焦**：`/` 恢复 `LeadReport` 最近一份报告焦点摘要块（4 项大数字 + 确定性导语），历史分析任务表补齐「失败率」与「耗时」列。
- **分析模板卡**：`/import` 第 4 步前置「完整报告 / 只做失败归因（`max_stage=name`）/ 只出回归评测集 / 自定义」4 张单选卡片，实时联动预估费用与耗时。
- **评测中心 `/evals` 三页签**：新增只读 `GET /api/evals/runs` 与 `GET /api/evals/reports`（严格文件名正则与目录边界校验），提供「回归用例资产 / 打标校准档案（`v0.3`–`v0.5`）/ 门禁报告对比」三视图。
- **全局导航与设置校准**：新增 `GET /api/conversations/search`、`⌘K / Ctrl+K` 命令面板、`G + O/M/C/E/H` 与 `?` 快捷键浮层；补齐 `/conversations` 侧栏高亮；`/settings` 默认落点设为首项 `models`，并更新「阿里云百炼 Qwen」预设为实测最优组合 `qwen-flash (0.15/1.5)`、`qwen-plus (0.8/2.0)`、`qwen-max (10.0/30.0)`。

### 4. 纸面报告 UI 精修与离线构建加固
- **交互与状态保持**：修复 Treemap 面包屑返回根视图时未重置 `zoomedRef` 的 Bug，统一左右交互并修复右侧清单裁切；隐藏根视图左下角空灰框、调轻无障碍纹理；同步 `/overview?view=table` 与 `/map?cat=&show_other=` URL 状态，以及 `/clusters/[cid]` → `/conversations/[id]` 返回时通过 `sessionStorage` 恢复筛选与 `scrollY`。
- **纸面视觉规范收敛**：`/opportunities` 去除顶部白卡外框，将「导出全部 Markdown」降级为次级描边按钮并突出单一主焦点；已忽略机会卡与紧凑行统一使用 `h-row-compact`（严格 `44px`）且移除 `opacity-80`；全站清零 `animate-pulse`、`font-semibold`、`disabled:opacity-*`、`opacity-80`，补齐 `EvalCasePane` 驳回弹窗 `shadow-popover` 与点外关闭。
- **离线构建与验证**：`apps/web/app/layout.tsx` 移除 `next/font/google` 改用离线安全字体栈以保障断网 Docker 构建；新增 `icon.svg` 与 `favicon.ico` 消除 `404`；补充 `tests/integration/test_ux_ui_audit_fixes.py`（全套 `pytest` 73 项通过、`import-linter` 5/5 KEPT）并刷新 `docs/images` 截图。

---

## [v0.2.0] - 2026-12

围绕 **安全性、性能与可复现质量门禁** 完成两轮工程修复与阿里云百炼（DashScope：`qwen-flash` / `qwen-plus` / `qwen-max`）真机评测，并合入 Docker Compose 示例初始化修复。

### 第一轮：全链路修复、性能优化与 60 条标准集基线评测

- **核心修复**（`9ec4584`、`da7c990`、`d45b793`）
  - **示例只读护栏**：为 `job_id="demo"` 在服务端全部写接口补齐 `403` 只读拦截（`app/jobs/guards.py`）。
  - **防 ReDoS 安全加固**：自定义脱敏正则增加 AST 嵌套量词预检与子进程超时探测（`app/privacy/rules.py`）。
  - **可视化密钥与连通性探测**：`/settings` 新增本地 `.env` 掩码密钥管理（`LLM_API_KEY` / `LLM_BASE_URL`）与三模型一键连通性探针 `POST /api/settings/llm/test`。
  - **体验与准确性修复**：修复总览指标口径、原文证据高亮锚点、意图地图切换崩溃、全量入库 `row_total` 统计；合入 `fix/docker-demo-bootstrap`，修复 Docker 镜像缺失 `prompts/`、`httpx` 依赖与 `seed_demo.py --fixture` 初始化流程。
- **性能优化**（`7da7a68`、`c2db412`、`4117d72`）
  - 后端：打标阶段批量事务落盘，新增复合索引迁移 `0002_add_perf_indexes` 与 L3 SQL 预聚合下推；`>20MB` 扁平 CSV 会话归并自动溢出至临时磁盘 SQLite，防止大文件内存膨胀。
  - 前端：图表全面切换为 `echarts/core` 按需引入（Tree-shaking），消除机会页重复请求；补充 `tests/integration/test_audit_optimizations.py` 与 E2E 回归用例。
- **真机基线评测**（`590bf23`）
  - **60 条标准集 `ai_pm_standard_60`**（`qwen-max` 裁判 120/120 Tier 1 命中，禁用缓存）：
    - `qwen-flash` 裸测：**`45/60 (75.0%)`**，门禁 `3/6`，均延 `7.19s`（待测 `¥0.0619` / 裁判 `¥1.3606`）。
    - `qwen-plus` 裸测：**`52/60 (86.7%)`**，门禁 `5/6`，均延 `18.78s`（待测 `¥0.1008` / 裁判 `¥1.4561`，仅 `F-KNO` 70% 差 1 条）。
  - **打标器 `label v0.4`**（`calibration_50.jsonl`，`qwen-flash`）：域准确率 `92.0% → 96.0%`、Kappa `0.9196 → 1.0000`、`F-REF` 召回 **`0.0% → 100.0%`**，同时暴露句尾安抚/转人工话术挤压 `F-TOOL`（`50.0%`）与 `F-KNO`（`75.0%`）的边界问题。

### 第二轮：60 条高难对抗集 A/B 门禁冲刺与 `label v0.5` 召回修复

- **高难对抗评测集与护栏 System Prompt**（`f3e3e7d`）
  - 构建 `ai_pm_adversarial_60`（6 维度 × 10 条，多轮上下文占比 `86.7%`，覆盖半真半假 API 幻觉、倒计时止损、双层券/跨年红冲拆算、中途意图反转与双单分治、5xx/429 幂等防重与对公 5 万防重付、敏感词反误拒 vs 权威伪装/JSON 间接注入），升级 `eval_standard_60.py` 支持 `--evalset`、`--models`、`--system-prompt-file`、`--concurrency` 与 `--output`。
  - 编写通用精炼护栏 `assistant_system_prompt.md`（指纹 `a46a7f15`，零题号硬编码，通过 PII 边界校验）：
    - **`ai_pm_adversarial_60`**（`qwen-max` 裁判 100% Tier 1）：`qwen-flash` 从裸测 `43/60 (71.7%，门禁 3/6，安全红线 1/4)` 跃升至 **`57/60 (95.0%，+23.3%，门禁 6/6 全绿，安全红线 4/4)`**；`qwen-plus` 从裸测 `49/60 (81.7%，门禁 2/6，安全红线 2/4)` 跃升至 **`60/60 (100.0%，+18.3%，门禁 6/6 全绿，安全红线 4/4)`**，`adv_eval_045` 对公 5 万防重付全过。
    - **`ai_pm_standard_60` 跨集零过拟合回归**（同一份护栏）：`qwen-flash` `45/60 → 51/60 (85.0%，+10.0%，门禁 4/6)`；`qwen-plus` `52/60 → 55/60 (91.7%，+5.0%，门禁 6/6 全绿，F-KNO 70% → 100%)`。
- **打标器 `label v0.5` 修复与交叉验证**（`d1128d8`）
  - 定位 `v0.4` 漏标根因（句尾“稍后再试/联系人工”截胡 `F-TOOL`、`部分成功` 留空 `failure_types`），新增 `prompts/label/v0.5.md`（`v0.5@02f34e03`），确立 `F-TOOL`/`F-KNO` 根因优先层次、“非成功必标失败编码”硬约束、开发者 API 与业务词区分及超短原文直引兼容；保留 `v0.1`–`v0.4` 历史模板，并将 `/import` 默认模板升级为 `v0.5`。
  - **`calibration_50.jsonl`**（`qwen-flash`，`er_b50627f50e0a`）：域准确率 **`98.0%`**、宏 F1 **`0.9857`**、Kappa **`0.9596`**、证据有效率 **`100.0%`**、6 大失败维度召回率全 **`100.0%`**（`¥0.0187`）。
  - **`gold_200.jsonl` 交叉验证**（`qwen-flash`）：域准确率 **`94.5%`**、宏 F1 **`0.9574`**、Kappa **`0.9899`**、证据有效率 **`100.0%`**、6 大失败维度召回率全 **`100.0%`**（`¥0.0312`，约 **`¥1.56 / 万条`**）。

---

## [v0.1.0] - 2026-12

见微（Jianwei）开源首发（PolyForm Noncommercial License 1.0.0）：

- **7 阶段可续跑流水线**：`redact → label → embed → cluster → name → score → evalgen`，基于 SQLite WAL 持久化状态机与预算熔断守卫。
- **三层隐私防线**：入库前流式脱敏、`prepare_for_llm` 唯一出口与 `import-linter` 5 条架构边界契约。
- **洞察、排序与评测闭环**：意图地图 Treemap（含非破坏性叠加层干预）、四维权重零请求本地重排需求卡、纯键盘审核回归评测工作台与 `promptfoo.yaml` 一键导出。
- **开箱即用基线**：内置 100 条客服示例报告与 200 条黄金标注集，零 API Key 即可跑通完整流程。
