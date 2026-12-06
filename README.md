# 见微（Jianwei）— AI 对话日志洞察、需求排序与回归评测工作台

> **见微知著，从真实失败对话里长出下一版产品的优先级与回归用例。**  
> 本项目采用 **[PolyForm Noncommercial License 1.0.0](LICENSE)** 开源：个人学习、研究与非商业使用完全免费，**严禁未经授权的任何商业用途**。

---

## 一、见微是什么？它能帮你做到什么？

很多团队上线 AI 客服、AI 助手或 Agent 后，每天积累成千上万条对话日志，却常常面对四个现实难题：
- **看不清用户在问什么**：人工翻看日志费时费力，不知道哪些高频场景占据了流量；
- **不知道模型在哪失灵**：只看到“整体满意度下降”，说不清究竟是幻觉、拒答、答偏还是接口超时导致；
- **排不出先改哪个问题**：不同业务价值权重不同，研发与产品很难量化“先修哪条性价比最高”；
- **修完一次下次又复发**：线上踩过的坑没有沉淀下来，每次改版 Prompt 或换模型只能靠肉眼回归。

**见微（Jianwei）** 就是一套可一键本地部署的 **AI 对话质量分析与评测闭环工作台**。你只需上传一份 `JSON / JSONL / CSV` 对话日志，系统就能自动完成 **隐私脱敏 → 意图聚类命名 → 失灵定位与溯源 → 需求优先级卡片 → 回归评测集导出**：

1. **三层防线隐私脱敏**：手机号、邮箱、身份证号、银行卡、密钥等敏感实体在入库与送检前实时替换为占位符（如 `[手机号]`、`[邮箱]`），原始敏感信息绝不入库、绝不出域。
2. **一屏看懂「在做什么 & 在哪失败」**：自动归纳一级/二级意图地图（Treemap），交叉统计 6 类模型失灵类型（`F-HAL` 幻觉、`F-OFF` 推诿敷衍、`F-TOOL` 工具故障、`F-INT` 意图误解、`F-REF` 过度拒答、`F-KNO` 知识过时）与用户情绪信号；**任意图表最多点击两次直达脱敏原文与证据高亮**。
3. **零延迟需求机会排序**：结合频次占比、失败率、业务价值权重与不满系数计算机会分，左侧滑动调参实现**零网络请求即时重排**，一键导出适合直接粘贴进飞书 / Notion 的结构化 Markdown 需求卡片（显式标记「建议 · 需人工判断」）。
4. **键盘流沉淀可复测评测集**：自动从失败会话截取**纯用户前序上下文（最多 3 轮，严禁助手失败回答污染）**、在簇内执行余弦 > 0.9 去重并生成「必须做到 / 不得做到」行为判定 Rubric；工作台支持全键盘流高速审核（`J/K` 切换、`Enter` 确认、`E` 编辑、`X` 驳回、`⌘Z` 撤销），一键导出 **PRD 标准 JSONL + `promptfoo.yaml`** 直接开跑回归评测。
5. **开箱即看的只读「示例报告」与离线可运行基线**：内置 100 条客服对话样例（6 大领域、6 类失败），无需 API Key 即可跑通完整 7 阶段流程；随时可在 `/settings` 切换任意 OpenAI 兼容大模型接口。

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

## 三、如何下载到本地（提供 3 种方式）

> Docker 方式只需要 Docker Desktop 或带 Compose v2 的 Docker Engine；本机源码方式需要 Python `3.12+`、Node.js `20+`。

### 方式一：`git clone` + Docker Compose 一键启动（最省心，推荐）

```bash
git clone https://github.com/letsgo-6/jianwei.git
cd jianwei
docker compose up --build --wait
docker compose exec -T api python -m scripts.seed_demo --fixture /app/demo-fixtures/demo_100.jsonl
```

初始化完成后，打开 [示例报告](http://127.0.0.1:3000/jobs/demo/overview)。无需 API Key；重复运行初始化不会重置已有示例。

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
# Windows: .venv\Scripts\python.exe -m pip install -e ".[dev]"
# macOS/Linux: .venv/bin/python -m pip install -e ".[dev]"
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
   - 若已安装 Docker：打开终端执行 `docker compose up --build --wait`，随后执行 `docker compose exec -T api python -m scripts.seed_demo --fixture /app/demo-fixtures/demo_100.jsonl`。
   - 若本地运行：参考上文「方式二」安装前后端依赖，并运行 `scripts/seed.ps1` 与 `scripts/dev.ps1`。

启动成功后，浏览器访问：
- **工作台首页**：`http://127.0.0.1:3000/`
- **预置只读示例报告**：`http://127.0.0.1:3000/jobs/demo/overview`
- **后端 Swagger 接口文档**：`http://127.0.0.1:8000/docs`

---

## 四、怎么用见微（4 步完成从日志到评测集）

### 第 1 步：零等待查看预置「示例报告」
进入首页 [工作台](http://127.0.0.1:3000/)，点击数据集表格最底行的 **「示例报告 → 查看 →」**，即可完整浏览 100 条示例客服日志产出的洞察看板、意图地图、机会卡排序与评测集。

### 第 2 步：导入你自己的对话日志（`/import`）
1. 点击左侧导航「**导入**」，拖入或选择 `.jsonl` / `.json` / `.csv` 日志文件（仓库自带测试样例 `services/api/data/demo/demo_100.jsonl` 可直接试用）。
2. 自动识别或手动映射会话 ID、角色、消息内容与时间戳，并查看前 5 条渲染预览与坏行统计。
3. 在「**脱敏预览**」确认默认内置规则（手机号 / 身份证号 / 邮箱 / 银行卡等）或添加自定义正则。
4. 选择全量或随机抽样与预算上限，点击「**开始分析**」——实时观测 7 阶段流水线与费用统计，随时支持中断续跑。

### 第 3 步：下钻排查失灵现场与导出需求卡
- **溯源原文**：在 `/jobs/[jobId]/overview` 或 `/jobs/[jobId]/map` 点击任一高频/高失败簇，下钻至单条脱敏原文，查看高亮证据与 AI 诊断结论；如需微调分组，可在簇详情页重命名、合并或排除，看板指标同步刷新。
- **机会排序**：切到「**机会**」标签页拖动权重滑块或切换口径预设（均衡 / 重失败 / 重不满 / 重价值），对关键问题点击「采纳」或填写原因后「忽略」，并一键导出 Markdown 需求卡。

### 第 4 步：键盘流审核并导出 `promptfoo` 回归评测集
- 切到「**评测集**」标签页，全程无需频繁挪动鼠标：
  - `J` / `↓` 下一条，`K` / `↑` 上一条；
  - `Enter` 确认当前条并跳下一条，`⌘Enter` / `Ctrl+Enter` 确认并停留；
  - `E` 编辑「必须做到 / 不得做到」条目，`X` 弹出 4 选 1 驳回窗并按 `1–4` 直选，`S` 跳过，`⌘Z` / `Ctrl+Z` 立即撤销。
- 审核结束后，点击右下角「**导出已确认的 N 条 (.jsonl)**」和「**下载 promptfoo.yaml**」，放在同一目录后配置模型 API Key 即可直接执行：
  ```bash
  npx promptfoo eval -c evalcases_<job_id>.promptfoo.yaml
  ```

### （可选）接入真实大模型 API
系统默认采用离线确定性 `mock` 模式以便零成本演示与调试；如需接入 DeepSeek、Qwen、OpenAI 等兼容接口：
1. 进入前端 `/settings` → 「模型映射」，将供应方切换为 `openai_compatible`，填写 `base_url` 与打标/命名/判定模型名称并调整价目表。
2. 参考根目录 `.env.example` 创建 `.env` 并填入 `JIANWEI_LLM_API_KEY`。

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

## 六、质量校准与工程实测指标

> 基于 `services/api/data/gold/gold_200.jsonl`（200 条黄金标注集）、`demo_100.jsonl` 及全量自动化门禁实测：

| 指标维度 | 评测基线 / 对象 | 实测结果 | 说明 |
|---|---|---|---|
| **意图领域准确率** | `gold_200.jsonl`（`v0.1` → `v0.2` → `v0.3`） | `70.5%` → `76.5%` → **`88.0%`** | `eval_labels.py --prompt-version v0.3 --dataset-path data/gold/gold_200.jsonl` |
| **失败判定一致性 (Kappa)** | `gold_200.jsonl`（`v0.1` → `v0.2` → `v0.3`） | `0.772` → `1.000` → **`1.000`** | 目标门槛 ≥ 0.75，全部达标 |
| **6 类失败召回率** | `gold_200.jsonl`（`v0.3`） | 6 类均 **`100.0%`** | 覆盖 `F-HAL/REF/INT/TOOL/KNO/OFF` |
| **证据原文可追溯有效率** | `gold_200.jsonl`（`v0.3`） | **`100.0%`** | 字符偏移精准落盘，高亮直接命中原文 |
| **单万条折算估算成本** | `gold_200.jsonl`（`v0.3`，单价 ¥2/¥8 每 1M） | **`¥6.47 / 万条`**（`¥0.1294 / 200 条`） | 远低于 ¥100 / 万条预算上线，缓存命中可再降本 |
| **示例报告产成品与审核通过率** | `demo_100.jsonl`（`seed_demo.py`） | 11 个 L1 簇 · 5 张机会卡 · 18 条主用例（确认 16 条，**`88.9%`**） | 满足人工确认通过率 ≥ 70% 门槛 |
| **全量工程门禁** | `.\scripts\check.ps1` | Pytest **58/58** · `import-linter` **5/5 KEPT** · Playwright **3/3** | 含 PII 100% 召回门禁、断点续跑与 Chrome 端到端冒烟 |

### 已知局限说明

1. **合成/公开数据与真实企业语料存在分布差异**：内置离线基线用于验证流水线闭环，接入实际业务线上模型后请以自身业务抽样运行 `eval_labels.py` 重新校准口径。
2. **规则脱敏对非结构化隐私的覆盖边界**：内置/自定义正则可精准拦截手机号、身份证号、银行卡、邮箱、密钥与 IP，但对口语化隐含地址或姓名仍存在漏报可能，高敏场景可前置挂载本地 NER。
3. **密度聚类（HDBSCAN）在小样本上的敏感度**：总会话低于百条且话题分散时簇划分易偏细碎，系统提供工作台内重命名/合并/排除叠加层及设置页聚类参数调优作为补充。

---

## 七、深入阅读与架构决策记录（ADR）

- 5 分钟演示脚本：[docs/demo-script.md](docs/demo-script.md)
- 架构决策记录（ADR）：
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
