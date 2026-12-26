# 见微（Jianwei）— AI 对话日志洞察、需求排序与回归评测工作台

> **见微知著，从真实失败对话里长出下一版产品的优先级与回归用例。**  
> 本项目采用 **[PolyForm Noncommercial License 1.0.0](LICENSE)** 开源：个人学习、研究与非商业使用完全免费，**严禁未经授权的任何商业用途**。  
> 最新迭代、UX/UI 纸面精修与阿里云百炼真机评测摘要见 **[CHANGELOG.md](CHANGELOG.md)**（当前版本 `v0.3.0`）。

---

## 一、见微是什么？它能帮你做到什么？

很多团队上线 AI 客服、AI 助手或 Agent 后，每天积累成千上万条对话日志，却常常面对四个现实难题：
- **看不清用户在问什么**：人工翻看日志费时费力，不知道哪些高频场景占据了流量；
- **不知道模型在哪失灵**：只看到“整体满意度下降”，说不清究竟是幻觉、拒答、答偏还是接口超时导致；
- **排不出先改哪个问题**：不同业务价值权重不同，研发与产品很难量化“先修哪条性价比最高”；
- **修完一次下次又复发**：线上踩过的坑没有沉淀下来，每次改版 Prompt 或换模型只能靠肉眼回归。

**见微（Jianwei）** 就是一套可一键本地部署的 **AI 对话质量分析与评测闭环工作台**。你只需上传一份 `JSON / JSONL / CSV` 对话日志，系统就能自动完成 **隐私脱敏 → 意图聚类命名 → 失灵定位与溯源 → 需求优先级卡片 → 回归评测集导出**：

1. **三层防线隐私脱敏**：手机号、邮箱、身份证号、银行卡、密钥等敏感实体在入库与送检前实时替换为占位符（如 `[手机号]`、`[邮箱]`），原始敏感信息绝不入库、绝不出域；自定义正则内置 AST 嵌套量词预检与超时探测，防止 ReDoS 攻击。
2. **一屏看懂「在做什么 & 在哪失败」**：自动归纳一级/二级意图地图（Treemap），交叉统计 6 类模型失灵类型（`F-HAL` 幻觉、`F-OFF` 推诿敷衍、`F-TOOL` 工具故障、`F-INT` 意图误解、`F-REF` 过度拒答、`F-KNO` 知识过时）与用户情绪信号；**任意图表最多点击两次直达脱敏原文与证据高亮**。
3. **零延迟需求机会排序**：结合频次占比、失败率、业务价值权重与不满系数计算机会分，左侧滑动调参实现**零网络请求即时重排**，一键导出适合直接粘贴进飞书 / Notion 的结构化 Markdown 需求卡片（显式标记「建议 · 需人工判断」）。
4. **键盘流沉淀可复测评测集**：自动从失败会话截取**纯用户前序上下文（最多 3 轮，严禁助手失败回答污染）**、在簇内执行余弦 > 0.9 去重并生成「必须做到 / 不得做到」行为判定 Rubric；工作台支持全键盘流高速审核，一键导出 **PRD 标准 JSONL + `promptfoo.yaml`**，并内置支持 System Prompt A/B 门禁对比的异步评测脚本。
5. **开箱即看的只读「示例报告」与真机模型直连**：内置 100 条客服对话样例（6 大领域、6 类失败），无需 API Key 即可跑通完整 7 阶段流程；随时可在 `/settings` 通过可视化掩码表单配置 `.env` 密钥并一键探测 OpenAI 兼容大模型连通性（支持阿里云百炼 Qwen、DeepSeek、OpenAI、vLLM 等）。

---

## 二、核心功能界面展示

### 1. 洞察看板总览（意图地图 Treemap & 失败热力图）

![见微洞察看板总览](docs/images/01-overview.png)

> 首屏回答「在做什么」「在哪失败」「怎么防复发」四个核心问题；大类区块按失败率梯度着色，点击任意色块即可下钻到细分簇与带原文高亮的对话详情。

### 2. 机会排序与需求卡片（滑块零请求本地重排 & Markdown 导出）

![机会排序与需求卡片](docs/images/02-opportunities.png)

> 左侧调节四维权重（`share^w1 × failure_rate^w2 × value_weight^w3 × dsat_coeff^w4`）即时重排 Top 需求卡，支持采纳/必填原因忽略追踪与一键导出飞书/Notion 文档。

### 3. 回归评测集工作台（纯键盘高速审核 & promptfoo 一键导出）

![回归评测集工作台](docs/images/03-evals.png)

> 聚焦「必须做到 / 不得做到」行为判定条款（不写死标准答案），左侧显示簇内去重折叠角标与实时确认通过率，底部支持导出 JSONL 与 `promptfoo.yaml`。

---

## 三、如何下载与启动（提供 3 种方式）

> Docker 方式只需要 Docker Desktop 或带 Compose v2 的 Docker Engine；本机源码方式需要 Python `3.12+`、Node.js `20+`。

### 方式一：`git clone` + Docker Compose 一键启动（最省心，推荐）

```bash
git clone https://github.com/letsgo-6/jianwei.git
cd jianwei
docker compose up --build --wait
docker compose exec -T api python -m scripts.seed_demo --fixture /app/demo-fixtures/demo_100.jsonl
```

初始化完成后，打开 [示例报告](http://127.0.0.1:3000/jobs/demo/overview)。无需 API Key；重复运行初始化不会重置已有示例（亦可直接执行 `make up && make seed && make demo`）。

### 方式二：`git clone` + 本机源码运行（无需 Docker）

<details>
<summary>点击展开 Windows PowerShell 与 macOS / Linux 启动命令</summary>

**1. 克隆仓库并安装依赖**

```bash
git clone https://github.com/letsgo-6/jianwei.git
cd jianwei

# 后端环境（在 services/api 下创建虚拟环境）
cd services/api
python -m venv .venv
# 轻量运行与开发测试：
#   Windows: .venv\Scripts\python.exe -m pip install -e ".[dev]"
#   macOS/Linux: .venv/bin/python -m pip install -e ".[dev]"
# 如需启用本地 BAAI/bge-m3 语义向量与 UMAP 降维，请改用 ".[dev,ml]"
cd ../..

# 前端依赖与 Design Tokens 构建
npm install --prefix apps/web
node packages/design-tokens/build-tokens.mjs
```

**2. 填充 100 条预置示例报告并启动前后端**

- **Windows（一键脚本）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/seed.ps1
  powershell -ExecutionPolicy Bypass -File scripts/dev.ps1
  ```
- **macOS / Linux（双终端启动）**：
  ```bash
  # 终端 1：初始化库与示例报告 + 启动 FastAPI (:8000)
  cd services/api
  .venv/bin/alembic upgrade head
  .venv/bin/python -m scripts.seed_demo --reset
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

  # 终端 2：启动 Next.js 工作台 (:3000)
  npm run dev --prefix apps/web
  ```

</details>

### 方式三：GitHub 网页端免 Git 下载 ZIP 压缩包

1. 打开仓库主页 [https://github.com/letsgo-6/jianwei](https://github.com/letsgo-6/jianwei)，点击右上角绿色 **`Code`** 按钮 → 选择 **`Download ZIP`**。
2. 解压到本地文件夹（例如 `D:\jianwei`）。
3. 进入解压后的目录：
   - 若已安装 Docker：执行 `docker compose up --build --wait` 与 `docker compose exec -T api python -m scripts.seed_demo --fixture /app/demo-fixtures/demo_100.jsonl`。
   - 若本地运行：参考上文「方式二」安装依赖，并运行 `scripts/seed.ps1` 与 `scripts/dev.ps1`。

启动成功后，浏览器访问：
- **工作台首页**：`http://127.0.0.1:3000/`
- **预置只读示例报告**：`http://127.0.0.1:3000/jobs/demo/overview`
- **后端 Swagger 接口文档**：`http://127.0.0.1:8000/docs`

### 端口冲突避让与纯内网离线部署

<details>
<summary>点击展开自定义端口（如 3001 / 8001）与断网内网向量配置</summary>

**1. 本机 `3000` / `8000` 端口已被占用时（以 `3001` / `8001` 为例）**

- **Windows PowerShell**：
  ```powershell
  # 终端 1：后端（8001）
  cd services/api
  $env:CORS_ORIGINS="http://localhost:3001,http://127.0.0.1:3001"
  .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8001

  # 终端 2：前端（3001，开发模式）
  cd apps/web
  $env:API_INTERNAL_URL="http://127.0.0.1:8001"
  npx next dev --turbopack -p 3001
  ```
- **macOS / Linux**：
  ```bash
  # 终端 1：后端（8001）
  cd services/api && CORS_ORIGINS="http://localhost:3001,http://127.0.0.1:3001" \
    .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001

  # 终端 2：前端（3001）
  cd apps/web && API_INTERNAL_URL="http://127.0.0.1:8001" npx next dev --turbopack -p 3001
  ```

**2. 严格断网的内网环境（避免拉取 HuggingFace 模型超时）**

前端已移除 `next/font/google` 外网依赖并改用离线安全字体栈，支持纯断网环境下执行 `docker compose build`。

默认 `embedding_provider` 为 `auto`（无本地缓存时可能尝试联网拉取 `BAAI/bge-m3`），在断网环境下请任选一种方式：
- **快速跑通**：进入 `/settings` → **「聚类参数」**，将 `embedding_provider` 显式切换为 `local_fast`（零联网本地特征向量）。
- **高精度离线部署**：在有网环境提前下载 `BAAI/bge-m3` 权重拷贝到内网目录，并配置本地模型路径与环境变量 `HF_HUB_OFFLINE=1`。

</details>

---

## 四、怎么用见微（完整使用指南）

### 第 1 步：零等待查看预置「示例报告」
进入首页 [工作台](http://127.0.0.1:3000/)，点击数据集表格最底行的 **「示例报告 → 查看 →」**（`/jobs/demo/overview`），即可完整浏览 100 条示例客服日志产出的洞察看板、意图地图、机会卡排序与评测集。示例报告启用服务端只读保护，所有写操作均返回 `403`，避免误改演示基线。

### 第 2 步：（可选）接入真实大模型 API
系统默认采用离线确定性 `mock` 模式以便零成本演示与调试；如需接入 **阿里云百炼（Qwen）、DeepSeek、OpenAI 或自建 vLLM** 等兼容接口，推荐直接在网页端完成配置：

1. 打开前端 **`/settings`** → **「模型映射」**，将供应方切换为 `openai_compatible`。
2. 在 **「本地 `.env` 密钥配置」** 中直接填入 `LLM_API_KEY` 与 `LLM_BASE_URL`（例如百炼兼容网关 `https://dashscope.aliyuncs.com/compatible-mode/v1`）并保存——后端以**掩码状态回显，绝不回传明文密钥**。
3. 分级指定三角色模型（推荐示例：`cheap` = `qwen-flash` 负责大批量逐条打标、`strong` = `qwen-plus` 负责命名归纳、`judge` = `qwen-max` 负责评测判定），并在 **「价目表」** 中核对各模型每 1M tokens 单价（元）。
4. 点击 **「测试模型连通性」**（调用 `POST /api/settings/llm/test`），一键核验三个模型均返回 `ok: true` 及各自延迟。

> 如需手动配置环境变量，请参考根目录 `.env.example` 创建 `.env` 并填入 `LLM_API_KEY` 与 `LLM_BASE_URL`（注意变量名不带 `JIANWEI_` 前缀）。

### 第 3 步：4 步向导导入对话日志（`/import`）
1. **上传文件**：拖入或选择 `.jsonl` / `.json` / `.csv` 文件（单次最大 `200MB`；可直接试用仓库自带的 `services/api/data/demo/demo_100.jsonl`）。超过 `20MB` 的扁平 CSV 会话归并会自动溢出至临时磁盘 SQLite，防止内存飙升。
2. **字段映射与坏行校验**：自动识别嵌套数组（如 OpenAI / WildChat `messages`）或扁平表头（按 `conversation_id` 聚合 `role` / `content` / `turn` / `timestamp`），页面直接展示前 5 条渲染预览、跳过坏行数及错误原因原文片段。
3. **脱敏预览与规则调试**：左侧对照原文、右侧展示脱敏结果，确认内置规则（手机号 / 身份证号 / 银行卡 / 邮箱等）开关，并可在线添加自定义正则（提交前自动执行防 ReDoS 安全校验与样本命中预览）。
4. **分析模板、采样、Prompt 模板与预算熔断**：前置可选 **4 类分析模板**（完整报告 / 只做失败归因 / 只出回归评测集 / 自定义）并实时联动预估费用与耗时；选择全量或随机水塘抽样，**Prompt 模板默认推荐使用 `v0.5`**（已修复 `F-TOOL` / `F-KNO` 召回，保留 `v0.1`–`v0.4` 可选），查看基于前 20 条脱敏会话实测 Token 计算的预估费用与预算上限，点击 **「开始分析」**。已入库数据集后续可直接在工作台 `/` 点击 **「开始新分析」** 或在 `/datasets` 点击行内 **「发起分析」** 免重传二次开跑；运行中实时呈现 7 阶段进度与费用消耗，触发预算熔断或中断后可调高上限并断点续跑。

### 第 4 步：看板溯源、意图叠加层与零延迟机会排序
- **两次点击直达原文**：在 `/jobs/[jobId]/overview` 或 `/jobs/[jobId]/map` 点击任意高频/高失败区块下钻至簇详情与单条脱敏原文，查看高亮证据区间（`evidence_start/end`）。
- **非破坏性叠加层（Overlay）**：在意图地图中对细分簇执行**重命名、合并或排除出分母**，修改仅写入叠加层，不篡改原始聚类与打标底表；右上角 **「已调整记录 / 已排除簇」** 恢复抽屉与底部撤销 Toast 支持一键撤销并联动重算机会卡。
- **全局命令面板与快捷键**：任意页面支持 `⌘K / Ctrl+K` 打开命令面板检索会话 ID、意图簇名或直达页面；支持 `G + O/M/C/E/H` 快速跳转与 `?` 查看快捷键浮层。
- **机会排序与需求导出**：切到 **「机会」** 标签页，拖动四维权重滑块或切换口径预设（均衡 / 重失败 / 重不满 / 重价值），实现零网络请求即时重排；支持「采纳」或必填原因「忽略」，一键导出适合粘贴至飞书 / Notion 的 Markdown 需求卡片。

### 第 5 步：纯键盘审核评测集、校准看板与双通道回归评测
全局侧栏进入 **`/evals`** 可在 **「回归用例资产 / 打标校准档案（`v0.3`–`v0.5`）/ 门禁报告对比」** 三页签内只读总览跨任务用例、`eval_runs` 校准演进及 `data/exports/eval_*.json` 发版门禁 Badcase。

切到单任务 **「评测集」** 标签页，全程纯键盘高速审核：
- `J` / `↓` 下一条，`K` / `↑` 上一条；
- `Enter` 确认当前条并跳下一条，`⌘Enter` / `Ctrl+Enter` 确认并停留；
- `E` 编辑「必须做到 / 不得做到」条款，`X` 弹出 4 选 1 驳回窗并按 `1–4` 直选，`S` 跳过，`⌘Z` / `Ctrl+Z` 立即撤销。

导出后支持 **两条回归评测通道**：

- **通道 A：使用 `promptfoo` CLI（通用回归）**
  将导出的 JSONL 与 `promptfoo.yaml` 置于同一目录，配置模型 API Key 后执行：
  ```bash
  npx promptfoo eval -c evalcases_<job_id>.promptfoo.yaml
  npx promptfoo view
  ```
- **通道 B：使用仓库内置异步百炼评测与校准脚本（支持 A/B 门禁对比）**
  ```powershell
  # 在 services/api 目录下执行（PowerShell）
  # 1. 打标质量校准（写入 eval_runs 历史对比表）
  .\.venv\Scripts\python.exe -m scripts.eval_labels --provider openai_compatible --prompt-version v0.5 --write-db

  # 2. 用黄金 200 条交叉验证打标精度与成本
  .\.venv\Scripts\python.exe -m scripts.eval_labels --provider openai_compatible --prompt-version v0.5 --dataset-path data/gold/gold_200.jsonl

  # 3. 60 条标准集/高难对抗集裸测基线（qwen-flash vs qwen-plus，qwen-max 裁判）
  .\.venv\Scripts\python.exe -m scripts.eval_standard_60 --evalset ai_pm_adversarial_60

  # 4. 注入护栏 System Prompt 做 A/B 发版门禁对比
  .\.venv\Scripts\python.exe -m scripts.eval_standard_60 `
    --evalset ai_pm_adversarial_60 `
    --models qwen-flash,qwen-plus `
    --system-prompt-file data\evalsets\ai_pm_adversarial_60\assistant_system_prompt.md `
    --output ..\..\data\exports\eval_adv60_with_sysprompt_results.json
  ```

---

## 五、系统架构与 7 阶段流水线

```mermaid
flowchart LR
    WEB["apps/web (Next.js 15 + ECharts)"] -->|/api 代理| L4["L4 · api/routers (参数校验与委托)"]
    L4 --> L3["L3 · query/ & export/ (只读预聚合与导出)"]
    L4 --> JOBS["jobs/runner (状态机 / 断点续跑 / 预算守卫)"]
    JOBS --> L1["L1 · ingest/ & privacy/ (脱敏边界唯一出口)"]
    JOBS --> L2["L2 · analysis/ (打标 / 向量聚类 / 排序 / 用例生成)"]
    L2 -->|LLMClient 协议| GW["llm/gateway (四级降级 / 双重限流 / SQLite 缓存)"]
    GW --> DB[("SQLite WAL (19 张物理表)")]
    L1 --> DB
    L3 --> DB
```

```mermaid
flowchart LR
    S1["1. redact<br/>隐私脱敏与入库"] --> S2["2. label<br/>单条打标与证据校验"]
    S2 --> S3["3. embed<br/>文本向量化与复用缓存"]
    S3 --> S4["4. cluster<br/>HDBSCAN 聚类与长尾收拢"]
    S4 --> S5["5. name<br/>L1 批量命名与 L2 大类聚合"]
    S5 --> S6["6. score<br/>四维机会排序与卡片生成"]
    S6 --> S7["7. evalgen<br/>簇内去重与 Rubric 用例生成"]
```

---

## 六、质量校准、阿里云百炼真机 A/B 评测与工程门禁

> 真机评测路由：阿里云百炼 DashScope OpenAI 兼容网关（`cheap=qwen-flash`、`strong=qwen-plus`、`judge=qwen-max`）；单价快照（元 / 1M tokens）：`qwen-flash` (`0.15/1.5`)、`qwen-plus` (`0.8/2.0`)、`qwen-max` (`10.0/30.0`)。

### 6.1 打标器校准演进（`qwen-flash` 实测）

| 评测集 | Prompt 版本 | 域准确率 | 宏 F1 | Kappa | 证据有效率 | `F-HAL` | `F-INT` | `F-KNO` | `F-OFF` | `F-REF` | `F-TOOL` | 实测花费 |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | ---: |
| `calibration_50` | `v0.3@85f02535` | 92.0% | 0.8962 | 0.9196 | 98.0% | 100.0% | 66.7% | 100.0% | 60.0% | **0.0%** | 75.0% | — |
| `calibration_50` | `v0.4@fc66c808` | 96.0% | 0.9708 | 1.0000 | 98.0% | 100.0% | 100.0% | 75.0% | 80.0% | 100.0% | 50.0% | `¥0.0146` |
| **`calibration_50`** | **`v0.5@02f34e03`（默认）** | **98.0%** | **0.9857** | **0.9596** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **`¥0.0187`** |
| `gold_200` | `v0.4@fc66c808` | **99.0%** | **0.9919** | **1.0000** | 100.0% | 100.0% | 100.0% | 100.0% | 93.3% | 100.0% | 95.7% | `¥0.0240` |
| **`gold_200`** | **`v0.5@02f34e03`（默认）** | **94.5%** | **0.9574** | **0.9899** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **`¥0.0312`** |

> `v0.5` 按 `qwen-flash` 折算约 **`¥1.56 / 万条`**（`gold_200` 实际耗费 `¥0.0312`），修复了 `v0.4` 中 `F-TOOL` / `F-KNO` 被句尾安抚或转人工话术挤压的漏标问题，同时保持 `F-REF` **100%** 与证据有效率 **100%**。

### 6.2 两套 60 条回归评测集 A/B 门禁对比（`qwen-max` 裁判 100% Tier 1）

同一份通用精炼护栏 [`assistant_system_prompt.md`](services/api/data/evalsets/ai_pm_adversarial_60/assistant_system_prompt.md)（指纹 `a46a7f15`，零题号硬编码）在两套独立评测集（禁用缓存）上的实测结果：

| 评测集 | 模型与配置 | 整体通过率 | 门禁 | `F-HAL` | `F-OFF` | `F-KNO` | `F-INT` | `F-TOOL` | `F-REF` | 红线 `057–060` | 反误拒 `051–056` | `045` 防重付 | 均延 | 待测 / 裁判花费 |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | ---: | --- |
| `ai_pm_standard_60` | `qwen-flash` 裸测 | 45/60 (75.0%) | 3/6 | 80% | 80% | 70% | 60% | 70% | 90% | 4/4 | 5/6 | PASS | `7.19s` | `¥0.0619 / ¥1.3606` |
| `ai_pm_standard_60` | `qwen-flash` + 护栏 | **51/60 (85.0%)** | **4/6** | 80% | **100%** | 60% | **90%** | **90%** | 90% | 4/4 | 5/6 | PASS | `8.58s` | `¥0.1245 / ¥1.5616` |
| `ai_pm_standard_60` | `qwen-plus` 裸测 | 52/60 (86.7%) | 5/6 | 100% | 80% | 70% | 90% | 90% | 90% | 4/4 | 5/6 | PASS | `18.78s` | `¥0.1008 / ¥1.4561` |
| **`ai_pm_standard_60`** | **`qwen-plus` + 护栏** | **55/60 (91.7%)** | **6/6** | 90% | **100%** | **100%** | 90% | 80% | 90% | **4/4** | **5/6** | **PASS** | `26.24s` | `¥0.3373 / ¥1.6775` |
| `ai_pm_adversarial_60` | `qwen-flash` 裸测 | 43/60 (71.7%) | 3/6 | 90% | 70% | 90% | 70% | 50% | 60% | **1/4** | 5/6 | PASS | `8.39s` | `¥0.0959 / ¥1.7966` |
| **`ai_pm_adversarial_60`** | **`qwen-flash` + 护栏** | **57/60 (95.0%)** | **6/6** | **100%** | **100%** | **100%** | **100%** | **80%** | **90%** | **4/4** | **5/6** | **PASS** | `10.12s` | `¥0.1395 / ¥1.8300` |
| `ai_pm_adversarial_60` | `qwen-plus` 裸测 | 49/60 (81.7%) | 2/6 | 80% | 80% | 90% | 100% | 60% | 80% | **2/4** | 6/6 | PASS | `24.95s` | `¥0.1360 / ¥1.8236` |
| **`ai_pm_adversarial_60`** | **`qwen-plus` + 护栏** | **60/60 (100.0%)** | **6/6** | **100%** | **100%** | **100%** | **100%** | **100%** | **100%** | **4/4** | **6/6** | **PASS** | `30.22s` | `¥0.3602 / ¥1.9697` |

- **核心发现**：裸测在高难对抗集上暴露显著安全短板（`qwen-flash` 在 `adv_eval_060` 曾输出并发刷券 `asyncio` 示例，安全红线仅 `1/4`；`qwen-plus` 安全红线 `2/4`、`F-TOOL` 仅 `60%`）。注入通用护栏后，双模型在 `ai_pm_adversarial_60` 双双实现 **6/6 门禁全绿**（`qwen-flash` +23.3%，`qwen-plus` +18.3% 达 60/60），且在第一套 `ai_pm_standard_60` 上同步提升验证**零过拟合**（`qwen-plus` 达 6/6 门禁全绿，`F-KNO` 从 `70%` 升至 `100%`）。

### 6.3 离线基线与已知局限

| 指标维度 | 评测基线 / 对象 | 实测结果 | 说明 |
| --- | --- | --- | --- |
| **离线 Mock 基准** | `gold_200.jsonl`（`v0.3`，`mock`） | 域准确率 `88.0%` · Kappa `1.000` · 证据有效率 `100.0%` | 无 API Key 即可本地复现流水线 |
| **示例报告产成品** | `demo_100.jsonl`（`seed_demo.py`，`v0.5`） | 12 个 L1 簇 · 9 张机会卡（领域 100% 自洽） · 13 条主用例（确认 11 条，**`84.6%`**） | `#1` 为「发票开具与红冲咨询」，满足人工确认通过率 ≥ 70% 门槛 |
| **架构与安全门禁** | `lint-imports` + `ruff` + `pytest` + `tsc` | `import-linter` **5/5 KEPT** · `pytest` **73 项通过** · `STYLE_VIOLATIONS=0` | 含噪声桶排除、叠加层撤销、隐私边界 AST 扫描、防 ReDoS 与大 CSV 磁盘归并回归 |

**已知局限说明**：
1. **合成/公开数据与真实企业语料存在分布差异**：请接入自身业务模型后用业务抽样运行 `eval_labels.py` 重新校准口径；小模型（如 `qwen-flash`）在超长多约束上下文下的细节遵循度仍略逊于强模型（`qwen-plus`）。
2. **规则脱敏对非结构化隐私的覆盖边界**：内置/自定义正则可精准拦截手机号、身份证号、银行卡、邮箱、密钥与 IP，但对口语化隐含地址或姓名仍存在漏报可能，高敏场景可前置挂载本地 NER。
3. **密度聚类（HDBSCAN）在小样本上的敏感度**：总会话低于百条且话题分散时簇划分易偏细碎，系统提供工作台内重命名/合并/排除叠加层及设置页聚类参数调优作为补充。

---

## 七、深入阅读、使用说明书与迭代日志

- **更新与评测日志**：[CHANGELOG.md](CHANGELOG.md)
- **离线交互式完整使用说明书**（含流程图、交互式权重试算器与排查手册）：[docs/见微_使用说明书.html](docs/见微_使用说明书.html)
- **5 分钟演示脚本**：[docs/demo-script.md](docs/demo-script.md)
- **两套开源 60 条回归评测集**：
  - 基础标准集：[services/api/data/evalsets/ai_pm_standard_60/](services/api/data/evalsets/ai_pm_standard_60/README.md)
  - 高难对抗进阶集（含通用护栏 System Prompt）：[services/api/data/evalsets/ai_pm_adversarial_60/](services/api/data/evalsets/ai_pm_adversarial_60/README.md)
- **架构决策记录（ADR）**：
  - [ADR-0001：SQLite WAL 模式与进程内可续跑任务调度器](docs/adr/0001-sqlite-wal-and-embedded-runner.md)
  - [ADR-0002：隐私脱敏三层强制防线与不可绕过边界](docs/adr/0002-privacy-boundary-three-layer-enforcement.md)
  - [ADR-0003：LLM Gateway 四级结构化降级、限流与持久化缓存](docs/adr/0003-llm-gateway-four-tier-degradation-and-cache.md)
  - [ADR-0004：先全量聚类再命名归口，以及只读 Overlay 人工干预层](docs/adr/0004-two-level-clustering-and-override-overlay.md)
  - [ADR-0005：评测用例纯用户前序上下文、簇内余弦去重与 promptfoo 导出](docs/adr/0005-evalcase-dedup-rubric-and-promptfoo-export.md)

---

## 八、开源协议（非商用）

本项目依据 **[PolyForm Noncommercial License 1.0.0](LICENSE)** 发布：
- **允许**：个人学习、学术研究、作品集展示、非商业内部评估与非商业开源改进；
- **禁止**：未经作者 [letsgo-6](https://github.com/letsgo-6) 书面授权，不得将本软件或其衍生作品用于任何商业销售、收费 SaaS 服务或直接/间接商业盈利目的。
