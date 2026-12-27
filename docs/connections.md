# Seal v0.9 · 连接管理中心

本机部署使用 `uv run start.py`。点「本机配置」可以一次编辑全部连接，保存自动重载。详见[本机接入和升级](uk-pof-pilot.md)。

v0.5 的[事项处理](issue-processing.md)也遵守全局连接暂停和项目模型授权设置。发起后不会自动切换供应商。运行期间若配置发生变化，Seal 会放弃返回的模型建议。

[启动与部署](../README.md) · [服务端模板](../.env.example) · [项目和模型配置](evaluation.md) · [路由预演](model-routing.md)

## 1　从工作台开始

打开侧栏「连接管理」，或在本机进入 [连接管理中心](http://127.0.0.1:3000/?view=connections)。所有项目共用一套凭据和检测历史。首页同时列出业务系统和模型服务，分别展示配置状态与最近一次检测结果。

- **刷新配置**只向 Seal 后端读取当前配置。后端在启动时加载环境变量，改完 `.env` 后请先重启。侧栏切换项目会保留当前页面。
- **管理**打开对应服务。可以查看检测目标、服务端字段清单和缺失项，跳转到项目、人员或模型设置。多个仓库或模型需要逐一选择。
- **复制模板**和**下载模板**只导出字段、说明与示例值。Jira 可选 Data Center 或 Cloud。导出的模板不会修改服务端，粘贴时请逐项合并，避免重复键或空值覆盖现有设置。
- **测试连接**需要在弹窗确认服务主机、项目和目标。一次确认只执行一个目标的检测。回到列表查看最近检测，点击「检测记录」可按服务筛选当前范围内最新 60 条。
- **暂停连接**与**恢复连接**对当前工作台的全部项目生效。暂停模型服务会影响该供应商的问答、评测与路由预演，其他已授权的候选仍按既有规则选择。暂停 Jira 禁止新建和恢复真实查询，已存快照及模拟数据可用。GitLab 和飞书暂停也会阻止对应的真实工作流工具调用。通知配置详见[交付跟进实战](business-workflow.md)。恢复不会主动发起外部请求，也不扩大服务端授权。

## Gemini

本机版使用 Google Gemini Developer API。所有项目共用一份密钥，项目授权和任务路由单独设置。升级后，已有的首选和备用顺序保持不变。

1. 在 [Google AI Studio](https://aistudio.google.com/apikey) 获取 API Key。打开 [本机配置 → Gemini](http://127.0.0.1:3000/?view=connections&setup=gemini)，开启「启用模型服务」，粘贴 Key，点「保存并应用」。首次使用 Seal 还需在「工作台」设置登录口令。密钥保存在本机私有 `.env` 中，页面不会回显。
2. 可以先留空「默认模型 ID」。重载后点「从已保存的服务获取模型」，从列表选择支持文本和 JSON 输出的型号，再次保存。也可以直接填写模型 ID，允许带 `models/` 前缀。其他授权 ID 每行一个。目录只做初筛，部分型号可能没有结构化输出权限。
3. 在「连接管理 → Gemini」点「测试连接」，核对目标后确认。Seal 只读取该模型的信息，不发送业务内容。检测成功说明模型可见并声明支持 `generateContent`。若未看到 Gemini 档案，请在「配置中心 → 模型管理」新增，选择「Google · Gemini」和已授权的 ID。曾修改过档案的用户也可在这里切换 ID。
4. 在「项目管理」为目标项目打开「允许使用外部模型」。在「模型路由」选中该项目和任务，将 Gemini 设为首选或备用，预演并保存。仅想试用时，可在「问 Seal」手动选择 Gemini，无需改动默认路由。
5. 用一条脱敏问题验证生成，例如“有哪些高优事项？”。确认接收方后提交并查看路由依据。真实生成受账号配额和计费规则约束。评测中心统计输出量时会计入 Google 返回的思考 token。

## 2　手动管理 API 和独立 Worker 的部署

1. 保持模拟模式，先核对项目、人员和仓库对应关系，在服务面板下载所需模板。可以分别检测获授权的 Jira 项目和 GitLab 仓库。
2. 在运行 Seal 的机器上创建本地 `.env` 或通过部署密钥提供配置。请用独立的长随机字符串设置 `SEAL_ACCESS_KEY`，最少 16 位。启用后浏览器登录名为 `seal`。在应用之外保存服务密钥。曾经贴进对话、日志或工单的真实密钥请先轮换。
3. 按下表配置各服务。GitLab、飞书与模型服务可以单独验证。真实 Jira 查询和 Jira 检测要求 `SEAL_MODE=jira`，启动时必须通过 Jira 配置校验。切换真实环境会隔离原来的模拟台账。
4. 重启 API 和独立 Worker。更新环境变量时请保持两者配置一致。打开对应项目，重新核对授权和检测范围再确认。
5. 如需验证真实模型的生成能力，到「评测中心」选择一条脱敏问题单独评测，可能产生费用。连接中心只查询目录。

## 3　每次检查能证明什么

| 服务 | 服务端配置 | 检查范围 |
| --- | --- | --- |
| Jira Data Center / Server | `SEAL_JIRA_URL`、`SEAL_JIRA_AUTH_MODE=bearer`、新签发的 `SEAL_JIRA_TOKEN`、`SEAL_ALLOWED_JIRA_PROJECTS=["FEL2WD"]`。`SEAL_JIRA_PEOPLE` 和 `SEAL_JIRA_KINDS` 分别填 username、数字类型 ID 到显示名的 JSON 映射 | 请求 `GET /rest/api/2/mypermissions`，核对 `BROWSE_PROJECTS` 明确为真。单个事项仍受事项权限限制 |
| Jira Cloud | `SEAL_JIRA_AUTH_MODE=basic`、账号邮箱 `SEAL_JIRA_ACCOUNT` 和 API Token，人员用 accountId，其他必填字段同上 | 请求 `GET /rest/api/3/mypermissions`。未核验搜索结果、建单或状态流转 |
| GitLab | `SEAL_GITLAB_URL` 填 HTTPS 根地址，`SEAL_GITLAB_TOKEN` 使用只读令牌，`SEAL_ALLOWED_GITLAB_PROJECTS` 填完整路径 JSON 数组。目标必须同时出现在项目配置中 | 请求 `GET /api/v4/projects/{编码后的路径}`，核对数字 ID 和完整路径。公开项目也可能可读。未检查代码、MR、分支或写入权限 |
| 飞书 | `SEAL_FEISHU_APP_ID` 与 `SEAL_FEISHU_APP_SECRET`，仅限自建应用 | 调用飞书官方 `tenant_access_token/internal` 签发租户令牌，核对成功码、令牌和有效期后丢弃。未检查聊天权限、通讯录、消息投递或 Webhook |
| Gemini | `SEAL_MODEL_ENABLED=true`、`SEAL_GEMINI_KEY`、`SEAL_GEMINI_MODEL`，可选 `SEAL_GEMINI_MODELS` | 用 `x-goog-api-key` 请求 Google 的 `GET /v1beta/models/{id}`，不发起推理 |
| OpenAI、DSH、Kimi | `SEAL_MODEL_ENABLED=true`、对应的服务地址、密钥和授权模型 ID。启用所选模型配置。发送业务内容另需项目授权 | 请求 `GET /v1/models`，核对目录中是否存在该 ID。不提交提示词。未列出时显示「未确认」，某些代理不支持该接口 |

DSH 与 Kimi 支持以 `/v1` 或 `/v1/chat/completions` 结尾的地址。DSH 本地 HTTP 需额外开启 `SEAL_DSH_ALLOW_LOOPBACK=true`。回环地址仅能指向后端所在的网络命名空间，云端的 `127.0.0.1` 无法直连个人电脑上的服务。无需给浏览器提供任何上游凭据。

## 4　判断状态与排查

| 提示 | 含义和处理 |
| --- | --- |
| 待配置 / 受限 | 先补齐服务端字段，再检查项目许可、服务暂停状态、目标白名单与模型启用状态 |
| 可检测 / 未检测 | 至少有一个目标符合本地条件。还没有当前配置对应的检测证据 |
| 通过 | 仅代表记录中的目标在检测当时通过表中那一项核验。其他目标需分别检测 |
| 权限受限 | 核对应用身份、令牌和只读权限。不要直接扩大写权限 |
| 不可用 / 未确认 | 检查网络、证书、限流、接口版本和目标名称。重定向和无法核验的响应不能通过 |
| 结果未知 | 超时或进程中断，没有自动重试。先查看检测记录，再决定是否手动重试 |

配置修订或 API 进程重启后，旧检测只保留在历史记录中。成员范围变更可能切换到独立的台账。运行中的检测会暂时阻止保存配置，真实 Jira 查询运行时需先完成或取消再暂停。当前按单 API 进程部署，刷新后请使用新页面生成的确认信息。

## 5　开发导读

- [连接服务](../backend/connections.py) 构造公开检查清单，按工作台、配置修订和服务检查目标。请求只包含服务、目标标识、配置快照和显式确认。服务地址、认证头和请求方法由后端决定。禁止自动跟随重定向。
- [本地台账](../backend/database.py) 先登记提交键和运行状态，再发出请求。相同键不会重复调用。检测超过 150 秒仍无结果的记录显示「结果未知」。只保存目标标识、状态、固定说明和耗时，令牌与上游响应正文不入库。
- [项目设置](../backend/preferences.py) 与 [路由](../backend/routing.py) 负责暂停策略和并发保护。[前端](../apps/web/src/Connections.tsx) 使用 OpenAPI 生成的类型，业务检测与模型推理分开。
- [后端测试](../tests/test_connections.py) 使用模拟 HTTP 传输验证权限、重定向、结果核验、重复提交与隔离。[浏览器测试](../apps/web/tests/connections.spec.ts) 验证模板、暂停与恢复、确认弹窗和检测记录。运行 `make check` 与 `make e2e` 可复查。
