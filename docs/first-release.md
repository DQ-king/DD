# Seal v0.1.0 运行与开发指南

> 这是首版教程。v0.2.0 增加了多项目模拟、成员设置、自动路由与外发确认，详见[配置中心指南](model-routing.md)。

[启动入口](../README.md) · [设计总览](architecture.md) · [首版验收用例](architecture.md#s20)

## 01　这版能做什么

当前范围是英国 POF 的 `FEL2WD`。你在浏览器选择创建日期、事项类型和负责人，服务端核验参数，后台分批读取并保存证据。可以查询、取消、查看进度、继续可恢复的查询、回看历史和按已核实事项提问。前端所有显示名称均使用 Seal，菜单和业务术语使用中文。

| 能力 | 可用范围 | 限制 |
|---|---|---|
| 只读汇总 | 模拟源或 Jira Cloud，手动选择首尾日期 | 无自动调度。其他现场项目、FMS 和 GitLab 未接入 |
| 事项 | 搜索、排序、状态卡片和多条件筛选、收藏、证据详情 | 收藏与紧凑布局存于当前浏览器。只展示所选查询内的收藏 |
| 运行记录 | 最近 50 次的条件、页进度、去重计数与事件时间线 | 已保存的记录是采集时快照，不能保证查询后 Jira 未变化 |
| 问 Seal | 按状态、负责人、编号、当天新增、高优先级或缺陷分析，最多展示 6 条引用 | 每问独立。默认关键词分析，未支持自由对话、多轮记忆、组合条件推理或执行指令 |
| 模型 | 可选 OpenAI GPT、DSH，默认全部关闭 | 仅识别查询意图。代码评审专用的 `kimi_pro` 将随 MR 模块接入 |

**不要将页面上的“已完成”用于封板。** 卡片使用现场 Jira 的状态类别。行内展示原始状态名。Bugfix DONE、合并、提测及 Git 工作项完成都需要后续单独取证。

## 02　跟着一条请求读代码

```mermaid
flowchart LR
  UI["React 工作台"] -->|提交表单| API["FastAPI 参数与身份检查"]
  API -->|登记查询| L[("SQL 台账")]
  W["Worker 认领一页"] -->|租约| L
  W -->|只读| S["模拟数据 / Jira Cloud"]
  S --> P["后端逐行复核"]
  P -->|同一事务保存结果与检查点| L
  L -->|快照与事件| API
  API -->|SSE / HTTP| UI
  UI -->|独立问题| Q["只读问答"]
  Q -->|意图识别| M["本地规则 / 可选 GPT 或 DSH"]
  Q -->|查询获准快照| L
```

1. **契约**　从 [contracts.py](../backend/contracts.py) 的 `RunRequest` 开始。项目范围、任务和模式都是枚举。未知字段、自由 JQL、显式空名单被拒绝。生成的 [前端类型](../apps/web/src/generated/api.d.ts) 来自 OpenAPI。
2. **入口**　[api.py](../backend/api.py) 统一校验访问口令、主机与同源请求。前端 [client.ts](../apps/web/src/client.ts) 提交 `Idempotency-Key`，网络错误后的相同重试复用原键。[ledger.py](../backend/ledger.py) 将回执和运行保存在一个事务。键相同且内容不同返回 409。
3. **运行时**　[worker.py](../backend/worker.py) 先短事务认领，再离开事务读取一页。租约为 45 秒，过期后可接管。旧进程带着旧租约返回时不能覆盖新结果。取消同样使租约失效。
4. **工具与边界**　[sources.py](../backend/sources.py) 统一两个数据源的读页接口。[domain.py](../backend/domain.py) 复核项目、人员、类型、创建时间和截止时刻。默认按伦敦业务日期计算，含首尾日，跨夏令时按下个当地零点切分。
5. **事实与证据**　[database.py](../backend/database.py) 用 `cases` 保存身份，`observations` 保存每次查询的不可变字段，`events` 保存进度，`runs` 保存状态和检查点，`receipts` 保存指令去重。远端 ID 在同一权限范围内唯一。改变操作者、实例、登录账号、时区或名单会隔离旧台账，首次收录数也会重新计算。
6. **展示与恢复**　[workspace.ts](../apps/web/src/workspace.ts) 先读快照，订阅 SSE 后再按进度补齐新行。断线时有轮询补偿。已提交页不会被问题页回滚。遇到循环游标、冲突快照、缺少末页证明或超过页数上限，界面显示原因并保留已有证据。
7. **模型网关**　[assistant.py](../backend/assistant.py) 只接受约定的意图类别。关键词匹配和可选远程模型共用同一套查询规则。数字、事项标题和引用均取自已授权快照。模型输出额外工具指令会校验失败。问答文本不会作为长期记忆写入台账。

### 做一次实验

运行 `uv run --frozen pytest -q tests/test_collection.py -k q05`。测试中第一页正常，第二页超时。观察 `PARTIAL`、两条已核实结果和恢复游标。再次读取后，重叠的远端 ID 只贡献一条，最后共有三条。再看 `q08` 如何模拟进程丢失租约。两者都保留原来的时间窗口。

## 03　从模拟切换到 Jira Cloud

默认不需要 `.env`。启动时如果模拟台账为空，系统会导入一轮示例。模拟数据按查询日生成最近七天的样例，跨日编号会变，不能用于真实趋势分析。启动真实模式不会自动查询。

1. 在项目根目录以 [.env.example](../.env.example) 为模板新建本地 `.env`，保留已有私有配置。限制文件访问权限。不要提交密钥、账号清单或本地数据库。
2. 先用获准的 Jira Cloud 只读账号确认站点、时区、类型 ID 和 accountId。当前适配器只支持站点根地址及邮箱配合 API Token，使用 [Jira Cloud 增强 JQL 查询](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/) 的 GET 接口。Data Center、OAuth 网关和自定义路径需要单独适配。
3. 填写以下变量，保存后重启 API 和 Worker。表中名称为配置键，示意 ID 不可当成真实值。

| 变量 | 填写方式 |
|---|---|
| `SEAL_MODE` | `jira` |
| `SEAL_OPERATOR`、`SEAL_TIMEZONE` | 当前操作者显示名和 IANA 业务时区，默认 `Europe/London` |
| `SEAL_ACCESS_KEY` | 单独生成至少 16 个字符的随机口令，建议 32 字节的十六进制值。浏览器 Basic 登录用户名固定为 `seal` |
| `SEAL_JIRA_URL` | HTTPS 站点根地址，例如 `https://example.atlassian.net` |
| `SEAL_JIRA_ACCOUNT`、`SEAL_JIRA_TOKEN` | 获准账号的邮箱和专用 API Token |
| `SEAL_JIRA_PEOPLE` | accountId 到本地唯一显示名的 JSON 映射，如 `'{"sample-id":"示例工程师"}'` |
| `SEAL_JIRA_KINDS` | 类型 ID 到本地显示名的 JSON 映射，如 `'{"10001":"缺陷","10002":"需求"}'`。问答的缺陷筛选识别“缺陷”或 Bug |

4. 选择同一账号、相同项目、类型、负责人和日期，在 Jira 和 Seal 分别查询。先比较编号集合，再核对边界时间、状态、负责人、来源链接及页数。无差异后再次查询，静态结果应满足“匹配数 = 首次收录数 + 已收录数”，第二轮首次为零。
5. 结果有缺页、未知权限或计数不符时，保留时间线，调整范围或连接后复查。每页均按观测时刻记录，上游持续变动可能造成差异。强制刷新 Jira 的即时权限撤销尚未实现。若撤销账号或缩小范围，应先停止相关服务并更新白名单及凭据，重新启动后核实旧记录已隔离。旧记录仍留在数据库中。

手动查询最长 366 天，按明确选择的范围读取。2026-12-09 的限制适用于设计中的自动采集，当前没有常驻调度。所有业务系统写入和飞书消息均未实现。台账包含标题、姓名、远端标识和分页信息，需保护数据库与备份。服务按单人本机使用设计，不应直接暴露到公网。

## 04　可选模型

本地查询和统计无需 API Key。只有允许将**问题原文**发送给供应商时，才打开 `SEAL_MODEL_ENABLED=true`。每次打开问答默认选中本地分析。选择远端模型时，问题本身可能含有个人信息、项目编号和代码片段，发送前需自行检查。

- OpenAI 使用 `SEAL_OPENAI_KEY` 和账户有权调用的 `SEAL_OPENAI_MODEL`。适配器走 Responses API，设置 `store=false`。ChatGPT 网页订阅与 API 访问分别管理。
- DSH 使用 `SEAL_DSH_URL`、`SEAL_DSH_KEY` 和 `SEAL_DSH_MODEL`。此版假定服务兼容 Chat Completions，地址要包含完整请求路径。
- 不自动附带 Jira 列表、描述、令牌或历史会话。上游拒绝、超时或输出校验失败时返回错误，由用户切换回本地分析。禁用时无法通过手工构造请求绕过模型名单。

## 05　部署与验收

**本机开发**　执行 `make install` 后，在两个终端分别执行 `make dev-api` 和 `make dev-web`。Vite 转发 `/api` 到本机 8901 端口。修改后端契约后用 `make schema` 重新生成类型并检查差异。

**独立 Worker**　使用 Docker Compose v2.24+。在项目根目录的 `.env` 中设置独立的 `SEAL_PG_PASSWORD`，建议用 `openssl rand -hex 32` 生成，不能复用 Jira 凭据。端口冲突时设置 `SEAL_PORT=3100`。运行以下命令。

```bash
docker compose up --build -d
docker compose ps -a
docker compose logs --tail 30 migrate api worker
```

迁移容器正常退出后，数据库、工作台和后台 Worker 各自运行。只向本机映射 Web 端口。`docker compose down` 保留数据卷。该部署使用独立的 PostgreSQL 台账，不会复制 SQLite 的历史。部署前应备份现有数据。在使用企业代理的构建环境，可通过 Docker BuildKit 的 `buildca` secret 临时挂载受信任 CA 证书包，保持 TLS 校验开启。

**回归检查**　从源码目录执行以下命令，浏览器测试会在 39127 端口启动独立模拟服务。系统已有 Chromium 时可以设置 `CHROMIUM_PATH` 跳过浏览器下载。

```bash
make install
make check
cd apps/web
npx playwright install chromium
npm run e2e
```

后端测试默认只访问临时 SQLite 和模拟传输。要验证 PostgreSQL，使用独立测试库，先对该库设置 `SEAL_DATABASE_URL` 并执行 `uv run --frozen alembic upgrade head`，再将 `SEAL_TEST_DB` 指向同一测试库运行 `uv run --frozen pytest -q`。测试会留下隔离的模拟数据。不要使用生产库。

## 06　下一步扩展

先完成真实 Jira 的单账号清单对照，再增加单事项预演。建议将写入意图、审批、执行和读回拆成独立接口。写入遇到超时时先对账。将来日报和周报需要观察窗口内的状态变化历史，仅靠本版创建日期列表无法还原期间完成量。完整规划见[架构设计第 23 至 29 节](architecture.md#s23)。
