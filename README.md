# Seal · 个人工作台

**v0.10.1 · 多项目 Jira 工作台**　[整体设计复盘与能力清单](docs/design-review-0.10.md) · [Mac 安装与更新](docs/upgrade.md) · [本机配置](http://127.0.0.1:3000/?view=connections&setup=local) · [英国 POF 团队接入](docs/uk-pof-pilot.md)

**查询和续办**　在「问 Seal」中核对项目与快照。工作台处理单条 Jira 后，重新打开台账优先显示最近 50 条记录中的最新非单项查询。对同一 Jira 再次点击「处理」，可在核验字段一致时继续上次的未完成记录。配置变更后，已有消息 ID 的飞书未知结果仍可在当前授权范围内只读对账。

在 Mac 上运行 [Seal.command](scripts/Seal.command) 可将 main 分支下载到 `~/Project/FDE/DD/SealCode`，并在以后的启动中检查更新。前端已经构建好。首次运行前请停止旧版服务。脚本会从同级的 `Seal0.8.0` 目录导入 `.env` 和 `.data`。后续运行只更新代码和依赖。

**使用 Gemini**　在本机打开 [Gemini 配置](http://127.0.0.1:3000/?view=connections&setup=gemini)，启用模型服务并保存 [Google AI Studio API Key](https://aistudio.google.com/apikey)。读取模型目录，选好默认型号后再次保存。在配置中心按项目授权、按任务设置路由。已有的首选与备用模型保持不变。[配置与验证方法](docs/connections.md#gemini)

接通 Jira 后，[工作台](http://127.0.0.1:3000/)默认汇总全部已配置项目近三个自然日的新建事项。每个项目只统计已配置且获授权的成员，支持按项目、负责人和状态筛选。点击「处理」可重新核验单条 Jira，进入手动处理、Seal 辅助或工作流。未接入 Jira 的演示环境保留 7 天模拟数据。

在[项目管理](http://127.0.0.1:3000/?view=connections&setup=projects)添加项目时，本机 Jira 接入默认选中 FMS 组的全部活跃成员。可在[人员管理](http://127.0.0.1:3000/?view=connections&setup=people)调整。详见[名单与升级说明](docs/upgrade.md#默认工作台)。

**工作流业务节点**　从「工作流 → 交付跟进 → 试运行」体验 Jira、GitLab、条件分支、模型分析、审批和飞书通知。真实通知默认关闭。详见[业务节点实战](docs/business-workflow.md)。

**工作流设计器**　在「工作流」选择一个模板，拖拽节点，校验并试运行。发布后选择事项启动，运行历史保留当时的版本与步骤结果。

**原有事项处理**　在事项列表点「处理」，选择「手动逐步」或「Seal 辅助」。在流程图里查看每一步，编辑草稿并保存本地记录。默认使用 24 条中文示例，姓名和编号均为模拟。项目目录沿用 `DD`。

[工作流设计与运行教程](docs/studio.md) · [事项处理与工作流实战](docs/issue-processing.md) · [连接管理中心指南](docs/connections.md) · [模型评测](docs/evaluation.md) · [配置中心与路由预演](docs/model-routing.md) · [环境变量模板](.env.example)

在「事项处理 → 模型路由」中，单独为「事项处理建议」设置项目首选与备用模型。默认由本地规则起草。使用外部模型前可核对接收方和内容，发起后不会自动切换。所有流程都基于选中的查询快照，保存仅更新 Seal 的台账。工作流中的飞书通知需要另行审批和确认。

打开「连接管理」，查看 Jira、GitLab、飞书、OpenAI、Gemini、DSH 和 Kimi 的配置缺口。凭据、检测和暂停状态全局共享。检查凭据前需要在服务端设置独立登录口令和所需的服务授权。在本机配置页面保存的密钥写入本机 .env，不会回显。所有外部检测均需手动确认。

点击「评测中心」，用同一组脱敏问题对照每个候选的意图判断。默认的两套本地规则可直接运行。点击「配置中心」，管理项目仓库、人员账号、模型计价与调用顺序。路由预演只计算选择结果，保存配置仅更新本地台账。

## 先跑起来

**Git 仓库**已包含构建好的页面。安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，进入 `DD` 目录，运行下面的命令。首次启动会安装锁定的 Python 依赖，需要网络。建议使用 Python 3.12。

```bash
uv run start.py
```

打开 [本机工作台](http://127.0.0.1:3000)。端口被占用时可在 `.env` 设置 `SEAL_PORT=3100`。用 Ctrl+C 停止。SQLite 台账保存在 `.data/`，重新启动后仍然保留。

**源码开发**需要 uv、Node.js 22.12 或更高版本和 npm。在仓库根目录运行 `make start`，或依次执行以下命令。

```bash
uv sync --frozen
npm --prefix apps/web ci
npm --prefix apps/web run build
uv run start.py
```

## 两分钟体验

1. 先点「进行中」卡片，打开任意事项，查看采集时间、来源页和证据编号。点击星标后在「我的收藏」里查找。
2. 在「问 Seal」里输入「哪些是高优先级事项？」。回答附带可打开的事项引用，分析范围为整次查询，列表搜索和筛选只改变当前视图。
3. 点击「查询 Jira」，选择「今天」并开始查询。首次打开模拟环境已经收录最近 7 天的样例，同一天再查今天会匹配 5 条，首次收录 0 条。
4. 在「运行记录」选择先前的查询，查看当时的结果、计数和执行时间线。临时故障可从上次成功保存的页继续。
5. 在「配置中心 → 模型路由」为高优事项设置首选与备用模型。回到「问 Seal」选择自动路由，回复下方可展开「路由依据」。
6. 打开「评测中心 → 开始评测」，在「有分歧」中查看同一个问题的不同判断。点「复用这组样本 → 编辑样本」增加测试题，重新评测。可导出 JSON 报告。
7. 在「连接管理 → Jira」中查看当前的配置清单，在底部选择 Data Center 模板并下载。下载不会变更项目或发起外部请求。
8. 在任意事项行点「处理 → 开始处理」。点流程图的「待确认信息」查看缺口，回到「人工确认」修改建议并保存。选择「重新发起 → 手动逐步」体验两个分支的先后顺序。

9. 在「工作流」选择「高优风险跟进」，试运行时切换高优先级、普通优先级和未知三种样例。退出推演后点「发布」，再选择一条示例事项运行。

**接入边界**　外部模型默认关闭。已授权项目共用 Jira 连接，按各自的成员范围隔离台账、处理记录和工作流。工作流能核验 Jira 和获授权的单个 MR。真实飞书通知仍限英国 POF 团队或其手工接入，需独立启用、逐次审批和确认。当前没有 Jira 或 GitLab 写入、代码评审、定时任务和版本封板。项目分析、日报周报、产品方案及版本管理属于后续规划。

[配置与部署、源码导读、验证方法](docs/first-release.md) · [环境变量模板](.env.example) · [后端测试](tests/) · [浏览器测试](apps/web/tests/)

## 设计与路线

[总体设计 v0.2](docs/architecture.md) · [总体架构](docs/architecture.md#s02) · [多模型网关](docs/architecture.md#s08) · [OpenAI 接入](docs/architecture.md#s22)

[工作台与业务模块](docs/architecture.md#s23) · [日报与周报](docs/architecture.md#s25) · [项目分析、项目与进度管理](docs/architecture.md#s26) · [产品方案与版本管理](docs/architecture.md#s27)

[首版范围](docs/architecture.md#s05) · [首版验收](docs/architecture.md#s20) · [扩展路线](docs/architecture.md#s28) · [扩展验收](docs/architecture.md#s29)

架构文档与软件独立编号。首版部署与查询教程仍可参考，模型选择与项目配置以新版指南为准。
