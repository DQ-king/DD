# 从读懂 Seal 到自己开发 Agent

以 [Seal 0.15.0 的源码快照](https://github.com/DQ-king/DD/tree/2f4f16b633de8669e42e97ac3c591d72efcf8e65) 为准。适合已经学过 Agent 概念、想读懂一个真实前后端项目的开发者。文中的文件链接指向同目录下的代码，后续行号变化时按函数名搜索。

**带着一个问题开始**　你问「有哪些高优先级事项？」，选中一条，打开工作流，生成交接意见，确认保存。模型在哪一步参与？如果你在另一个标签页又点了一次确认，谁能阻止重复执行？

先用[实验一](#start)看到结果，再对着调用链读代码。最后给工作流加一个真正可拖拽的「交接提示」节点。

| 你想学什么 | 从哪里开始 | 读完能做到什么 |
| --- | --- | --- |
| 01　跑通实例 | [三个离线实验](#start) | 不连接公司系统也能跑请求、下断点 |
| 02　找到代码 | [从页面追到后端](#map) | 分清工作台、问答、固定流程和可视化工作流 |
| 03　事实与记忆 | [追踪一条 Jira](#evidence) | 解释为什么同一个事项有多份证据 |
| 04　模型与上下文 | [谁选择模型、谁组织答案](#models) | 追到实际发出的字段与结构化结果 |
| 05　规划与运行时 | [把画布变成可恢复的步骤](#runtime) | 预测下一步和暂停原因 |
| 06　工具与权限 | [从一次 Fix 变更看可靠写入](#tools) | 分清同意、提交、读回和对账 |
| 07　动手开发 | [给 Seal 加一个节点](#build) | 做一次从 Python 到 React 的小改动 |
| 08　调试与评估 | [遇到问题先查哪里](#debug) | 复现失败、检查证据、写回归测试 |
| 09　独立设计 | [把方法用到日报 Agent](#next) | 设计下一项能力的输入、工具和验收条件 |

<a id="start"></a>
## 01　先跑起来，看见一次完整的执行

### 准备独立练习目录

下面按 Mac 现有目录写。先确保本机源码已经更新到包含本文的版本。日常部署仍留在 `SealCode`，练习用 Git 复制出单独的 `SealLab`。这样，研究代码、生成类型和重建前端都不会影响正在使用的工作台。不要复制 `.env`、`.data` 或令牌。

```bash
cd "$HOME/Project/FDE/DD"
git clone --local SealCode SealLab
cd SealLab
# 让使用 Seal.command 自带 uv 的电脑也可以直接调用 uv
export PATH="$HOME/Project/FDE/DD/SealCode/.uv-bootstrap/bin:$PATH"
uv sync --frozen
uv run --frozen pytest -q -s docs/agent-lab/test_reading.py
```

如果已经创建了练习目录，直接进入它运行后两条命令即可。源码要求 Python 3.11 或更高版本。首次准备 Python 和依赖可能需要联网。**三个实验本身不需要模型密钥、企业网络或运行中的 Seal**。练习代码清除测试进程中的 `SEAL_*` 设置，禁用 `.env`，只在临时目录建库，模型请求交给内存中的模拟服务。

### 读输出，再看代码

打开 [test_reading.py](agent-lab/test_reading.py)。这是一组会验证结果的可执行例子，使用了项目本身的路由、调度器和模型解析代码。

| 实验 | 先预测，再运行 | 应看到的关键结果 |
| --- | --- | --- |
| [一 · 从快照到保存](agent-lab/test_reading.py#L27) | 连点查询两次会建几个任务？刷新后能接着做吗？ | 同一个采集 ID，`QUEUED → SUCCEEDED`。从问答证据启动工作流，`review` 等待你，确认后 `SAVED`，旧请求返回 409 |
| [二 · 条件调度](agent-lab/test_reading.py#L133) | 风险检查仅针对高优事项，优先级未知怎么办？ | 高优 `DONE`，普通 `SKIPPED`，未知 `FAILED`。前两种都能到人工确认 |
| [三 · 模型契约](agent-lab/test_reading.py#L154) | 模型在正确分类之外夹带一个操作字段会怎样？ | 合法结果为 `urgent`，多余字段触发 502，明确的写请求被本地拦下，模拟服务只收到两次请求 |

样本 Jira 编号随日期变化。第一次读只看实验一里的四段编号注释和 `assert`。这些断言就是一次操作的预期行为。想单独重跑第二个实验，可用下列命令。

```bash
uv run --frozen pytest -q -s docs/agent-lab/test_reading.py::test_2_schedule
```

**在浏览器里看同一套机制**　从练习目录执行 `uv run --frozen python -m tests.browser_server`，打开 [本机示例工作流](http://127.0.0.1:39127/?view=studio)。选择「FMS 修复交付」点「试运行」。[这个启动入口](../tests/browser_server.py) 使用前端构建产物、模拟数据和临时库，服务退出后临时数据会清理。按 Ctrl+C 停止，运行浏览器自动化测试前也要释放这个端口。

<a id="map"></a>
## 02　先按页面找入口，再读实现

Seal 把企业系统的事实、模型建议、流程决策和用户确认分开保存和处理。追一条请求时，先找前端调用了哪个接口，再找后端实际执行的函数。

```mermaid
flowchart TB
  UI["React 页面"] --> C["client.ts · 带项目的 HTTP 请求"]
  C --> API["api.py · 校验请求并选择项目范围"]
  API --> Q["采集 · Ledger + Worker"]
  API --> A["问答 · routed_answer"]
  API --> F["快捷处理 · Workflows"]
  API --> S["工作流 · Studio"]
  Q --> J["Jira 或示例数据源"]
  Q --> D[("台账 · 快照与证据")]
  D --> A
  D --> F
  D --> S
  A --> M["ModelGateway · 分类或结构化建议"]
  F --> M
  S --> M
  S --> G["graph.py · 编译与推进"]
  S --> T["studio_desk.py · 逐步确认"]
  T --> W["Jira / GitLab · 写入与核验"]
```

**只想学 Agent 内核时**，先看 [graph.py](../backend/graph.py) 里的 `progress` 和 [assistant.py](../backend/assistant.py) 里的 `ModelGateway`。UI、接入配置和数据库可以在遇到具体疑问时再回来看。

### 从一个按钮追到函数

下表的接口统一省略 `/api/v1` 前缀。先在页面文件中搜 `client.`，再到 [client.ts](../apps/web/src/client.ts) 查接口路径，最后在 [api.py](../backend/api.py) 搜同一段路径。

| 入口 | 前端入口或方法 | 请求 | 后端第一站 |
| --- | --- | --- | --- |
| 工作台近期 Jira | [Recent.tsx](../apps/web/src/Recent.tsx) · `recent` | `GET /recent/{key}` | [read_recent](../backend/recent.py#L82) |
| 工作台 FMS Fix | [Recent.tsx](../apps/web/src/Recent.tsx) | `GET /jira/fixes` | [Desk.fixes](../backend/jira_desk.py#L406) |
| 事项列表查询 | [workspace.ts](../apps/web/src/workspace.ts) · `start` | `POST /runs` | [Ledger.command](../backend/ledger.py#L68) |
| 问 Seal | [Assistant.tsx](../apps/web/src/Assistant.tsx) · `preflight → ask` | `POST /routing/question`、`POST /runs/{rid}/ask` | [decide、routed_answer](../backend/routing.py) |
| 事项处理的内置流程 | [WorkflowPage.tsx](../apps/web/src/WorkflowPage.tsx) | `POST /flows` | [Workflows.start](../backend/flows.py#L402) |
| 拖拽流程试运行 | [Editor.tsx](../apps/web/src/studio/Editor.tsx) · `rehearse` | `POST /studio/simulate` | [rehearse](../backend/graph.py#L504) |
| 正式发起已发布流程 | [Launch.tsx](../apps/web/src/studio/Launch.tsx) · `startGraph` | `POST /studio/runs` | [Studio.start](../backend/studio.py#L476) |
| 确认、模型授权、审批 | [Studio.tsx](../apps/web/src/studio/Studio.tsx) · `step` | `POST /studio/runs/{rid}/advance` | [Studio.advance](../backend/studio.py#L672) |
| 在流程里实际修改 Jira | [DeskStep.tsx](../apps/web/src/studio/DeskStep.tsx) · `deskStep` | `POST /studio/runs/{rid}/desk/{node}` | [run_desk](../backend/studio_desk.py#L81) |

**容易找错的地方**　直接点工作台标题修改 Jira，走 [JiraDrawer.tsx](../apps/web/src/JiraDrawer.tsx) 和 `/jira/issues/{key}/preview`、`/confirm`。从工作流修改同一张票，走上表最后一行。两条路共用 `JiraApprovals`。修复所有写入都遇到的问题，应先看共享服务。只有特定流程续办失败，优先看 `studio_desk.py`。

### 服务从哪里启动

1. [start.py](../start.py) 负责本机启动。`LocalConfig.boot` 读取本机配置，Alembic 升级表结构，随后组装数据库、FastAPI 和 Uvicorn。默认地址是 `127.0.0.1:3000`。
2. [create_app](../backend/api.py#L72) 把 `Ledger`、`Worker`、`Directory`、`Workflows` 和 `Studio` 组装到一起。`lifespan` 管理后台线程。页面资源来自 `apps/web/dist`，开发时修改 `apps/web/src`。
3. [project_ledger](../backend/api.py#L209) 按请求项目读取配置，经过 [scoped](../backend/preferences.py#L240) 生成当前作用域。`Depends(project_ledger)` 表示 FastAPI 会替路由调用这个函数。跨项目排错时先看 `scope.namespace`。
4. [local.py](../backend/local.py) 管本机连接配置，[preferences.py](../backend/preferences.py) 管项目、成员、模型档案和路由规则。一个全局服务凭据能否使用、当前项目允许查谁、当前任务选哪个模型，是三个不同问题。

**阅读 Python 的最小词汇**　`class X(Closed)` 声明可校验的输入或输出，默认拒绝额外字段。`model_validate` 将数据校验为对象，`model_dump(mode="json")` 把对象变回可序列化数据。`with db.transaction()` 包住需要一起提交或一起回滚的本地改动，无法回滚已经发到 Jira 的 HTTP 请求。前端的 `type Step = S['GraphNode']` 则从生成的 API 类型里取同一份结构。

<a id="evidence"></a>
## 03　事实与记忆，追踪一条 Jira

**阅读目标**　解释昨天看到「待处理」、今天看到「进行中」时，为什么旧工作流还可以展示昨天的证据。

从实验一的 `collect()` 开始。这里走「事项列表」的持久化采集路径。工作台近期列表通过 `read_recent` 即时读取，单看它的返回值找不到完整的工作流证据链。

1. **接单**　[POST /runs](../backend/api.py#L434) 调用 `Ledger.command`。采集范围校验通过后留下 `Receipt` 和状态为 `QUEUED` 的 `Run`，返回 HTTP 202。相同作用域、相同请求键和参数返回原任务，同键换参数会产生冲突。
2. **读一页**　[Worker.dispatch → tick](../backend/worker.py#L138) 选择项目并领取任务。`claim` 取得临时执行权，`fetch` 根据游标读取一页。实验用 [FixtureSource](../backend/sources.py#L48)，实际 Jira 的请求构造与解析在 [JiraCloudSource](../backend/sources.py#L101)。实验关闭后台线程，显式调用 `dispatch`，便于逐页断点观察。
3. **校验与保存**　[verified_rows](../backend/domain.py#L61) 校验请求范围与返回行，[Worker.store](../backend/worker.py#L77) 再检查本次执行权是否有效，记录事项、快照、下一页和事件。这样过期的旧任务不会覆盖新任务进度。
4. **引用**　[item_view](../backend/ledger.py#L42) 把数据库观测转为 API 的 `Item`。问答返回带 `evidence_ref` 的证据，启动工作流时将这个值填入 `StartGraph.evidence`。[flows.source](../backend/flows.py#L135) 会在项目范围内再查一次，核实这份证据现在仍可用。

### 看到四种 ID，先分清它们各自标识什么

| 数据模型 | 回答的问题 | 两次重新采集同一事项 |
| --- | --- | --- |
| [Run](../backend/database.py#L96) · `run_id` | 哪一次查询，范围、截止时间、完成度如何？ | 使用新请求键发起，得到新的查询 ID |
| [Case](../backend/database.py#L126) · `case_id` | 同一作用域下，远端内部 ID 对应哪件事？ | 同一事项保留身份 |
| [Observation](../backend/database.py#L134) · `evidence_ref` | 这一次具体看到哪些字段？ | 同一事项有两份证据，即使显示标题没变 |
| [StudioRun](../backend/database.py#L202) · `Instance.id` | 用哪一个流程版本，处理哪一份证据，进行到哪一步？ | 可以对同一份证据发起不同处理 |

`Item.key` 是给人看的 Jira 编号，`Case.external_id` 是远端内部标识。`first_seen` 描述这件事首次进入当前台账的情况，判断今天新建要看 `created_at` 和工作时区。如果查询只拿到前两页，`complete=False` 必须保留。没有读到第三页，无法断言第三页没有高优事项。

**和 Memory、RAG 的关系**　让流程可以续办的是 `StudioRun.steps`，让历史回答可回查的是 `Observation`，长期偏好由 `Preferences` 保存。此处的问答直接检索结构化快照并按字段过滤。它没有把 Jira 描述做成向量索引，也没有把所有历史对话交给模型。将来做文档 RAG，可以沿用项目范围和证据引用，另外设计文档分块、检索、引用定位与版本失效。

**动手验证**　在实验一中把 `page_size=2` 改成 `5`，在拿到 `snapshot` 后打印 `snapshot["pages"]`。页数应变化，`counts["distinct"]` 不应变化。然后读 [test_q01_identity_snapshot](../tests/test_collection.py#L93) 和 [test_q05_partial_resume](../tests/test_collection.py#L159)，看身份和缺页恢复是怎么被测试的。

<a id="models"></a>
## 04　模型与上下文，谁选择模型，谁组织答案

同一句「有哪些高优先级事项？」在系统里有三个不同的结果。路由任务名是 `jira.urgent`，分类结果是 `urgent`，最终数字来自当次查询中 `rank == "high"` 的记录数。想改统计口径，先看 [answer](../backend/assistant.py#L176)。

### 先读「问 Seal」的一次调用

```text
Assistant.tsx  →  client.preflight  →  task_for  →  decide
               →  client.ask        →  routed_answer
                                         └─ answer
                                            ├─ ledger.snapshot · 检查查询状态
                                            ├─ gateway.classify · 返回一个 Intent
                                            ├─ ledger.items · 读快照并过滤
                                            └─ Answer · 统计、证据、完整性
```

- [task_for](../backend/routing.py#L50) 根据文字选择任务，先识别代码修改和评审等受限请求。[decide](../backend/routing.py#L93) 选择授权的模型档案。固定策略先处理，再看本次手选。自动匹配时先项目、后全局，同一层的 Jira 专项规则优先于通用问答。
- [routed_answer](../backend/routing.py#L184) 在后端重算策略。存在外部接收方时，确认的配置版本必须匹配。问答路径遇到 `503` 才会尝试下一位已授权候选。输出格式错误产生的 `502` 不走这条回退路径。
- [ModelGateway.classify](../backend/assistant.py#L55) 的本地分支使用关键词规则。远端分支只发固定分类指令和用户问题，要求得到 `{"intent":"urgent"}` 这样的结果。`Choice` 是允许分类的枚举契约，拒绝未知字段。**用户问题本身也可能含敏感信息**。
- [answer](../backend/assistant.py#L176) 在本地按人员、编号与分类筛选，核对读前读后事件序号，并带回最多 6 条证据。结果显示 10 项、只附 6 条记录时，统计与举例的数量可以不同。

实验三直接构造 `ModelGateway`，目的是单独观察返回值校验。产品代码通过路由和确认后才会发出请求。这里能学到 Tool Calling 的一个前置能力，即限定模型能表达的意图。当前程序由服务端选择要执行的操作，尚未实现模型自由选择工具并反复调用的循环。

### 工作流里的模型还能看到什么

| 路径 | 传给模型的业务输入 | 输出在哪里校验 |
| --- | --- | --- |
| 问答远端分类 | 用户输入的问题 | [Choice](../backend/assistant.py#L30) 的 `intent` |
| 内置事项处理 | [model_input](../backend/flows.py#L166) 组合类型、状态分类、优先级、目标和补充说明 | [Advice](../backend/flows.py#L42) 的建议和待确认问题 |
| 可视化流程的模型分析、起草 | [input_fields](../backend/graph.py#L269) 先取类型、状态分类、优先级和目标，按节点加入分析重点、已完成上游的 MR 状态 | [Studio.generate](../backend/studio.py#L874) 请求 `Advice`，建议 2 至 4 条，问题 1 至 3 条 |
| 工作流里的处理摘要 | [action_summary](../backend/graph.py#L311) 在本地组合已完成的查询与工作台操作 | 只汇总上游结果，没有上游结果时显示快照 |

**一个常见误解**　前一步输入了「周五再确认」，后面的模型不一定能看到。`input_fields` 是该模型的输入边界。`assemble` 在模型返回后才会把人工补充等内容组合进本地草稿。要新增可外发字段，先定义来源、必要性、展示给用户的确认内容，再改输入构造和测试。不要直接传整个 `run` 对象。

### 想换模型，从哪层改

- **已有供应商换模型或调整优先级**　先用[模型路由配置](model-routing.md)，看 `Decision.candidates` 每一项的 `ready` 和 `reason`。重点核对连接暂停、`model_enabled`、凭据、项目 `allow_remote`、模型 ID 和档案启用状态。
- **新增供应商**　从 [ModelGateway.structured](../backend/assistant.py#L85) 看 OpenAI Responses、Gemini 和聊天补全接口的差异，再看 [gemini.py](../backend/gemini.py) 与 [适配器测试](../tests/test_gemini.py)。沿着 `settings → local → preferences → routing.provider_config → ModelGateway` 查配置和调用链，再补连接检查、配置页与评估。保持业务层使用同一份 `Choice` 或 `Advice`。
- **新增任务**　对照 [TASKS、LOCKED 和 LIVE](../backend/preferences.py#L23)。例如 `weekly` 已可表达路由偏好，完整周报执行器仍需开发。普通 Kimi 模型接入也不代表 `kimi_pro` 代码评审已开放，目前评审和代码修改请求会被拦下。

**自测**　实验三里模拟模型返回 `{"intent":"urgent","action":"assign"}`。即使用户说的是高优事项，模型附加的动作也会让整个响应校验失败。把 `action` 换成 `comment` 仍应失败。再对读 [临时故障回退测试](../tests/test_configuration.py#L172) 和 [模型上下文字段测试](../tests/test_business.py#L369)。

<a id="runtime"></a>
## 05　规划与运行时，把画布变成可恢复的步骤

打开 [工作流设计器使用示例](desk-nodes.md)，再打开 [graph.py](../backend/graph.py)。画布上的位置由 `layout` 表达，执行顺序由 `edges` 表达。Seal 当前采用人编排的有向无环图（DAG）。节点 `plan` 可以生成分析建议，运行时的下一步由代码根据图和状态选择。

![FMS 修复交付模板。顺着箭头阅读，第二行从右向左执行](images/desk-nodes.png)

### 先理解这三个对象

| 对象 | 例子 | 作用 |
| --- | --- | --- |
| [GraphNode](../backend/graph.py#L68) | `{"id":"note","kind":"summary","name":"处理摘要"}` | `id` 指图中具体节点，`kind` 选择实现，`name` 是界面名称 |
| [Stage](../backend/graph.py#L230) | `steps["note"].status`、`output`、`fix_key` | 一次运行时这个节点的状态、产物和证据 |
| [Walk](../backend/graph.py#L264) 与 [Instance](../backend/studio.py#L153) | `state="WAITING"`、`steps["review"].status="WAITING"` | 前者表示一次推进结果，后者还携带运行 ID、修订号、版本和事项 |

**为什么实验一用 `note` 而不用 `summary` 做 ID？** 同一类型的节点可能出现多次。类型决定运行逻辑，ID 决定读写哪一个节点的状态。另有少数基础节点固定 ID，见 `RESERVED` 和 `GraphNode.valid`。

### 调度器怎样决定下一步

1. [Graph.well_formed](../backend/graph.py#L137) 检查 ID、连线引用和必需节点。[compile_graph](../backend/graph.py#L160) 构造前驱表 `before`，检查循环、断线、审批顺序和工作台操作串联规则，再返回拓扑顺序。能保存的草稿仍可能无法发布。
2. [progress](../backend/graph.py#L391) 顺序扫描节点。只推进 `PENDING` 且所有前驱已 `DONE` 或 `SKIPPED` 的节点。两个独立分支可以分别就绪，汇合点要等所有前驱。图允许分支不等于每个节点都开一个线程。
3. 本地计算走 `run_local`，人工补充和定稿通常停在 `WAITING`。需要授权的模型、实时查询或通知会停在 `CONSENT`。工作台节点则等待用户打开专用表单。
4. [persist](../backend/studio.py#L197) 把步骤和整次运行状态保存到 `StudioRun`，增加 `revision`。用户操作后，服务端带着已有步骤再次调用 `progress`。已完成节点不再满足 `PENDING` 条件。

**用实验二手算一次**　图为 `source → risk → draft → review`，风险节点带 `when="high"`。初始阶段所有节点都是 `PENDING`。

| 样本 | source | risk | draft | review | 整体状态 |
| --- | --- | --- | --- | --- | --- |
| high | DONE | DONE | DONE | WAITING | WAITING |
| normal | DONE | SKIPPED | DONE | WAITING | WAITING |
| unknown | DONE | FAILED | PENDING | PENDING | FAILED |

普通事项可以跳过风险检查后继续。未知优先级没有足够信息决定是否跳过，`matches` 返回 `None`，本次推演停止。再看 `condition` 节点，条件未命中时会设置 `bypass`，让独立分支跳过，直到汇合点。

### 试运行、正式运行和恢复

- **试运行**　[rehearse](../backend/graph.py#L504) 根据样本临时构造 `Item` 和 `Stage`，调用相同的 `progress`。试运行的 `answers` 用于模拟人工回答，不保存正式实例，不代表企业接口可用。
- **发布与启动**　[Studio.publish](../backend/studio.py#L344) 冻结 `StudioRelease`。只移动节点不会产生新执行版本，见 `Graph.execution`。[_start](../backend/studio.py#L528) 绑定 `release`、`evidence` 和配置版本，再保存首次推进结果。草稿改到 v2，原有实例仍引用 v1。
- **确认与继续**　[Studio.advance](../backend/studio.py#L672) 先比对 `revision`，然后校验操作、节点状态和适用的接收方与字段。实验一最后一次请求带旧修订号，由此返回 409。
- **耗时调用**　[advance_graph](../backend/api.py#L263) 在返回状态为 `RUNNING` 时安排后台任务 `Studio.generate`。生成结束再次检查版本和状态，防止迟到结果覆盖后续操作。前端 [Runner](../apps/web/src/studio/Studio.tsx#L215) 轮询读回。运行超过 150 秒未更新时，读取逻辑会把运行中的状态视为 `UNKNOWN`。
- **批量执行**　[batch_start](../backend/studio.py#L481) 一次接收 2 至 30 条目标，各自创建实例。要把多个事项合成一篇周报，需要另外定义数据聚合步骤。

**记住三个版本号**　`release.number` 表示流程定义的发布版本，`run.revision` 表示当前进度修订次数，`row.config` 记录运行依赖的配置版本。排查冲突前先确认变化的是哪一个。

<a id="tools"></a>
## 06　工具与权限，从一次 Fix 变更看可靠写入

设想从现场 Jira 新建 FMS Task，接着设版本、建 GitLab Issue。先读 [test_live_chain_with_target_propagation](../tests/test_studio_desk.py#L65)，里面的 `site` 是模拟的远端服务。重点看每次确认后 `run.steps` 中多了什么，以及 `site.writes` 最终记录了几次写入。

```mermaid
sequenceDiagram
    actor U as 使用者
    participant P as DeskStep
    participant S as run_desk
    participant A as JiraApprovals
    participant D as 本地台账
    participant J as Jira 或 GitLab
    U->>P: 打开操作并选择目标
    P->>S: load
    S->>J: 读取原单和目标关系
    P->>S: preview + edit
    S->>A: prepare 并生成本次预览
    A-->>P: 返回变更内容、账号、过期时间和签名
    U->>P: 确认本次写入
    P->>S: confirm + approval
    S->>A: 复查快照、身份和确认范围
    A->>D: 同一事务登记写入并占用步骤
    A->>J: 发起一次写入
    A->>J: 读回目标字段
    A->>D: 保存核验结果
    S->>D: sync 同步步骤
    S-->>P: 下一步、被拒绝或结果待核验
```

### 按这个顺序设置断点

1. [DeskStep.request](../apps/web/src/studio/DeskStep.tsx) 根据动作提交 `load`、`preview`、`confirm`、`ack` 或 `reconcile`。`ack` 用于已核对的只读详情、已有 Fix 或可核验的已有工作项。它不能代替写入确认。
2. [resolve_target](../backend/studio_desk.py#L41) 从原单及经过核验的关联里选目标。[check_edit](../backend/studio_desk.py#L72) 限制实际动作，例如评论节点不能夹带改负责人。在工作流中，确认上下文包含作用域、运行 ID、节点 ID、修订号和目标 Jira 编号。
3. [prepare](../backend/jira_changes.py#L77) 把业务编辑转换为远端请求、预览文案和读回依据。`JiraApprovals.confirm` 再核对快照和预览，预览有效期为 30 分钟，服务重启需重新预览。
4. [reserve](../backend/studio_desk.py#L230) 与 [JiraChange 登记](../backend/jira_changes.py#L277) 在同一数据库事务中完成。此时写入记录为 `SENDING`，流程节点先记作 `UNKNOWN`，并保存 `receipt`。即使请求途中断线，后续请求也能找到本次操作，避免另一个窗口再次发出同一变更。
5. [verify](../backend/jira_changes.py#L177) 与 [gitlab_items.verify](../backend/gitlab_items.py#L101) 读取目标字段。[sync](../backend/studio_desk.py#L114) 根据写入记录更新步骤。核验通过后，`fix_key` 把本次选定的 Fix 传给后续节点，`work_item` 保存核验过的链接。

| 远端现象 | 怎么理解 | 如何处理 |
| --- | --- | --- |
| 返回 201，读回的关联和编号一致 | `VERIFIED` | 完成本节点并推进 |
| 明确返回 403 | `REJECTED` | 回到等待状态，核对权限后重新预览 |
| 连接超时，或成功响应后读回失败 | `UNKNOWN` | 查原凭证，只读核验。即使用户重试也不能自动再发一次写请求 |

**练习一次网络异常**　运行下面的测试，观察 `site.timeout` 前后 `len(site.writes)`。测试模拟评论写入后失去可靠结果，恢复后只读核验。通过标准是写入总数仍为 1。

```bash
uv run --frozen pytest -q tests/test_studio_desk.py::test_no_skip_no_replay_no_cross_approval
```

**几个不同层次的“完成”**　一个 `Stage.DONE` 只表示该步骤完成。整条流程 `SAVED` 表示运行定稿已保存。Jira 的 `DONE` 要读真实 Jira 状态。MR 合并还要看 GitLab 事实。飞书通知另走 [business.execute](../backend/business.py#L230) 和 `Dispatch`，发送前重新核验 Jira 和已读取的 MR。机器人不会因为你保存了定稿就自动发送。

<a id="build"></a>
## 07　动手开发，给 Seal 加一个「交接提示」节点

**这一章是练习。** 参考实现放在 [handoff.patch](agent-lab/handoff.patch)，日常版的节点库保持原样。建议先按下表自己写，再对照参考实现。想先看效果，可以直接在第 01 章的独立副本里应用补丁。

**需求**　读取采集快照里的负责人、状态和优先级。高优事项追问影响范围和下一次反馈时间，普通事项只问反馈时间，未知优先级要求先核实。提示应出现在草稿与人工确认中。练习不调用模型，也不修改 Jira。

### 手写时，按这六处改动走

| 步骤 | 修改位置 | 怎么知道改对了 |
| --- | --- | --- |
| 1 | 新建 `tests/test_handoff.py`，参考 [test_rehearsal_and_condition](../tests/test_studio.py#L167) | 构造 `source → h1 → draft → review`，`h1.kind="handoff"`。最初会因为未登记类型而失败 |
| 2 | [backend/graph.py](../backend/graph.py) 的 `Kind`、`run_local` 和 `assemble` | 校验接受新类型，提示按优先级变化，`review.output` 里能找到这条提示 |
| 3 | [studio/model.ts](../apps/web/src/studio/model.ts) 的 `kinds` 与 `prepare` | 定义名称、图标、样式、说明，允许从连线加号插入 |
| 4 | [Editor.tsx](../apps/web/src/studio/Editor.tsx) 的「分析与起草」分组 | 左侧节点库出现可选择的「交接提示」 |
| 5 | [Inspector.tsx](../apps/web/src/studio/Inspector.tsx) 的 `Fields` | 右栏能解释数据来自快照，且不会转派负责人 |
| 6 | 新建 `apps/web/tests/handoff.spec.ts`，参考 [studio.spec.ts](../apps/web/tests/studio.spec.ts) | 在浏览器插入节点、试运行、切换样本，检查最终草稿 |

核心逻辑只有一个分支，放在 `run_local` 中。

```python
if n.kind == "handoff":
    next_step = {
        "high": "请优先确认影响范围和下一次反馈时间。",
        "other": "请先核实优先级。",
    }.get(item.rank, "请确认下一次反馈时间。")
    return f"快照负责人 {item.assignee}，状态 {item.status}。{next_step}"
```

**为什么节点变绿了，草稿却没有这段文字？** `run_local` 的返回值进入当前节点的 `output`。还需要把 `handoff` 加入 `assemble` 收集的节点类型。`action_summary` 专门汇总已核验的操作，交接建议不应混在里面。这个练习要把节点放到「生成跟进草稿」前。

### 在全新练习副本使用参考实现

仅在尚未手改这六个文件时执行 `git apply`。补丁对应 0.15.0，若检查失败，先用 `git status` 查看练习副本的版本和已有改动，再按表格手工对照。

```bash
cd "$HOME/Project/FDE/DD/SealLab"
git switch -c learn/handoff
git apply --stat docs/agent-lab/handoff.patch
git apply --check docs/agent-lab/handoff.patch && git apply docs/agent-lab/handoff.patch
uv run --frozen pytest -q tests/test_handoff.py
```

预期三种优先级的用例全部通过。接着准备 Node.js 和 npm，推荐 Node.js 22.12+ 或 24。依赖安装和首次下载 Chromium 需要联网。浏览器练习与日常部署互相独立。

```bash
npm --prefix apps/web ci --no-fund --no-audit
make schema
make web
uv run --frozen python -m tests.browser_server
```

打开 [练习工作流](http://127.0.0.1:39127/?view=studio)，点「新建工作流 → 分析与起草 → 交接提示」，再点「梳理现状」到「生成跟进草稿」之间的加号。点「试运行」，把高优样本切换为普通样本。交接提示应随之变化。按 Ctrl+C 停止练习服务，然后运行浏览器测试。

```bash
(cd apps/web && npx playwright install chromium)
npm --prefix apps/web run e2e -- tests/handoff.spec.ts
git status --short
```

[Makefile](../Makefile) 中的 `make schema` 先从 FastAPI 导出 `.data/openapi.json`，再生成 [api.d.ts](../apps/web/src/generated/api.d.ts)。`Kind` 来自这份契约。`make web` 运行 TypeScript 检查并重新构建 `dist`。补丁只包含六个手写文件，生成文件由这两个命令更新。不要手改生成的类型或压缩后的 JavaScript。

### 现在脱离参考答案

给 `handoff` 增加一条规则，已完成的事项提示「请核对关闭依据及未完成的关联工作」。先写失败用例，再改逻辑。可对照 [flows.outline](../backend/flows.py#L208) 中 `item.category == "done"` 的判断。`rehearse` 内置的三个样本均为待处理，需要在测试中自己构造一条已完成的 `Item` 交给 `progress`。不要把高优样本改成已完成来迁就测试。

<a id="debug"></a>
## 08　调试、追踪和评估

### 第一次打断点

在 VS Code 或 PyCharm 选择练习副本中的 `.venv/bin/python` 作为解释器，工作目录选仓库根目录。调试第 01 章的测试，优先用实验二。也可以用 Python 自带的调试器，直接在终端输入下列命令。

```bash
uv run --frozen pytest -s --trace docs/agent-lab/test_reading.py::test_2_schedule
```

进入 `(Pdb)` 后，输入 `b backend/graph.py:395` 在调度循环中暂停，`c` 继续，`p n.id` 看当前节点，`p before[n.id]` 看前驱，`p steps[n.id].status` 看执行前状态。`n` 单步，`c` 到下一次断点，`q` 退出。行号随版本变化时，在 `progress` 的 `step = steps[n.id]` 所在行设置断点即可。首次暂停应看到 `'source'`、`[]`、`'PENDING'`。

| 现象 | 第一处断点和观察量 | 对照测试 |
| --- | --- | --- |
| 查到的事项太少 | `verified_rows`、`Worker.store`，看日期、成员、页游标与 `complete` | [查询范围与缺页恢复](../tests/test_collection.py) |
| 模型没按想法选 | `routing.decide`，看 `task`、`source`、`candidates`，再看 `confirmed_revision` | [模型优先级和回退](../tests/test_configuration.py) |
| 加节点后无法发布 | `GraphNode.valid` 检查参数，`compile_graph` 检查依赖、末端和串行限制 | [非法草稿与发布](../tests/test_studio.py#L134) |
| 工作流卡住 | `progress` 中看前驱状态、`bypass`、`recipient`。若等待输入，转看 [inbox.waiting](../backend/inbox.py#L48) | [手动检查点](../tests/test_studio.py#L98) |
| Jira 与快照不一致 | [verify_jira](../backend/business.py#L127) 比较标题、负责人、状态、优先级和类型，核对是否确有业务变化 | [字段变化、刷新与重开](../tests/test_business.py#L460) |
| 不确定外部操作是否已成功 | `stage.receipt`、`JiraChange.state` 和 `verify`。先对账，避免重复提交 | [超时与重复确认](../tests/test_studio_desk.py#L92) |

**分清追踪和评估。** 追踪解释某一次运行发生了什么。采集用 `run_id` 找 [timeline 与事件流](../backend/api.py#L461)，可视化流程用 `Instance.id` 找 `steps` 和 `revision`，远端写入继续查 `receipt`。调试时只记需要的状态与关联标识，避免打印请求头、配置对象、原始业务正文和上游完整响应。

评估回答某种策略在一组样本上表现如何。Seal 的 [evaluation.py](../backend/evaluation.py) 里，`measure` 执行分类，`summarize` 汇总命中率、耗时、失败与可得成本。数字缺失时不要擅自记成零。模型能正确识别 `urgent`，仍需单独测试过滤、授权、超时恢复和页面交互。详见[评估中心](evaluation.md)。

**改完一项功能后**，先跑自己的单测，修改接口时先 `make schema`，再跑 `make check` 和 `make e2e`。第 01 章实验位于 `docs` 下，需显式指定文件执行。团队的真实 Jira 字段、权限和工作流兼容性仍要在授权环境中另行验证。

<a id="next"></a>
## 09　独立设计，把读到的代码用到日报 Agent

**下面是留给你的设计练习，0.15.0 尚未提供这条日报流程。** 第一版只回答「给定项目和日期，截至采集时，该日新建了多少事项？哪些高优事项还没有完成？」先生成带证据的本地草稿。这个问题可以用现有快照回答，而且结果容易手工核对。

### 先写一个纯函数，再决定模型放在哪里

第一步只实现「从完整快照统计」这件事。下面是可插入实验一的小练习。在 `answer = ...` 之前插入代码，整段缩进到与这行相同的位置。文件顶部已导入 `datetime`。此时已经有了 `client`、`rid`、`snapshot`、`cfg` 和 `today`。实验数据少于一页，正式实现必须读取到末页。

```python
from datetime import date

def daily_facts(items, day: date, tz):
    unique = {row["case_id"]: row for row in items}
    new = [
        row for row in unique.values()
        if datetime.fromisoformat(row["created_at"]).astimezone(tz).date() == day
    ]
    urgent = [row for row in new if row["rank"] == "high" and row["category"] != "done"]
    return {
        "新建": len(new),
        "高优且未完成": len(urgent),
        "需跟进证据": [row["evidence_ref"] for row in urgent],
    }

page = client.get(f"runs/{rid}/items?limit=100").raise_for_status().json()
assert snapshot["complete"] and page["next_cursor"] is None
facts = daily_facts(page["items"], today, cfg.tz)
assert facts["新建"] == 5 and facts["高优且未完成"] == 2
assert daily_facts(page["items"] * 2, today, cfg.tz) == facts
```

为什么这里预期是 2 条，而实验一问答返回 3 条？[样本数据](../backend/sources.py#L17) 里有一条高优事项创建于前一天。问答查询近三个自然日，日报只纳入目标日。注意区分采集接口返回给浏览器的分页与 Worker 从 Jira 读取时的分页。

**再想一个问题**　能把 `category == "done"` 的数量直接写成「今天完成」吗？不能。快照只能证明观测时的状态，且这次按创建日选取的集合会漏掉更早创建、今天完成的事项。要回答「今天完成」需要扩大查询范围并获取状态流转时间。只有两次快照时，只能表述为「在两次观测之间从未完成变为完成」，仍可能漏掉期间反复打开和关闭的事项。

### 从这个函数扩展到一个可用的 Agent

| 待设计的部分 | 可以复用 | 你要新做的决定 |
| --- | --- | --- |
| 输入与工具 | `Query`、`Ledger.items`、`Item` | 明确项目、工作时区、起止日期、截至时间和数据完整性。跨页出现同一身份的冲突快照要停止核实 |
| 记忆与证据 | `Case`、`Observation` 的身份和证据 | 保存报告的查询 ID、统计口径、证据引用和版本，避免拿今天的最新值覆盖昨天的报告 |
| 规划与运行时 | `compile_graph`、`progress` 的前驱校验和等待机制 | 单事项图以一个 `Item` 为输入。日报跨事项，先设计集合输入和聚合结果，决定是否需要新的报告运行记录 |
| 上下文与生成 | `decide`、`ModelGateway.structured`、`Advice` 的契约模式 | 先用规则算数字，再让模型基于获准字段提出跟进建议。引用必须属于输入证据集，模型不可用时仍能展示统计 |
| 人工确认与外发 | `Studio.advance` 和 `Dispatch` 的思路 | 编辑草稿、确认接收方、确认发送分别处理。新报告需要自己的去重依据和内容核验 |
| 评估与追踪 | `tests/test_collection.py`、`tests/test_business.py` | 覆盖重复行、部分结果、跨日、空数据、模型编造编号、发送超时。分别测事实准确率和写入次数 |

### 判断自己是否已经能独立改代码

- 能从页面上的一个按钮定位到 API、业务函数和验证它的测试。
- 能说出模型真正看到的字段，能用一个坏响应证明多余字段会被拒绝。
- 能手算一张图的下一步，解释 `SKIPPED`、`WAITING` 与 `UNKNOWN` 的不同处理方法。
- 能为新节点写出「触发、跳过、输入未知」的测试，再到界面验证草稿里的最终结果。
- 能指出一份报告中的每个数字来自哪次查询，并说明这次查询还不能证明什么。

建议按「实验一 → 实验二 → 交接提示 → 实验三 → 日报统计」练一遍。第一次独立改动，优先选择能用具体输入和预期结果说清楚的需求。

[回到开头](#start) · [工作流配置指南](workflow-guide.md) · [工作台节点说明](desk-nodes.md) · [项目开发接续摘要](seal-context.md) · [早期总体设计](architecture.md)
