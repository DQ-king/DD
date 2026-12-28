# Seal 0.13 · 本机安装与英国 POF 接入

使用 Git 更新、多项目工作台和模型排查请看 [Mac 更新与工作台指南](upgrade.md)。

## 启动和升级

在能访问业务系统的电脑安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，将下载包解压到自己的私有目录，进入包含 `start.py` 的 `Seal` 文件夹。包内已有构建好的前端。首次启动需联网获取 Python 依赖。以后每次都使用同一条命令。

```bash
uv run start.py
```

打开[本机配置](http://127.0.0.1:3000/?view=connections&setup=local)。服务仅监听本机回环地址。关闭时在终端按 Ctrl+C。需要变更端口时，在 `.env` 里单独填写 `SEAL_PORT=3100`，重启后按终端打印的新地址访问。

**从 0.7.2 升级**　先停止旧服务，备份原来的 `.env` 和整个 `.data`。将新包解压至新目录，把原来的这两项复制到新目录中，与 `start.py` 放在同一级。保留隐藏文件和文件夹。旧版只在终端输入过的密钥需要首次保存一次。登录原来的 Jira 账号，并使用相同的事项类型和人员范围，即可继续查看对应台账。原团队数据默认在 `.data/uk-pof.db`，普通工作台默认用 `.data/seal.db`。显式设置的 `SEAL_DATABASE_URL` 优先。

## 一次配置

第一步，在「连接管理 → 本机配置 → 工作台」设置登录口令。至少 16 位可打印 ASCII 字符，可以包含英文、数字和符号。登录用户名固定为 `seal`。可以先把要用的几项都填好，再统一保存。

| 位置 | 要填写的值 | 保存后的行为 |
| --- | --- | --- |
| Jira | 打开「英国 POF 团队接入」，输入 Data Center PAT | 核对当前账号、项目浏览权限、类型，预加载 FMS 候选名单 |
| GitLab | 选择「填入 POF 预设」，保存 GitLab Token。读取用 `read_api`，建单通常需要 `api` | 可从 Jira 详情在代码仓创建 Issue，工作流可读取 MR |
| 飞书 | 自建应用 App ID 和 App Secret | 连接测试只验证应用身份。需要通知时，另行启用发送、设置群名、chat_id 和群白名单。发送仍受工作流审批约束 |
| OpenAI | 启用模型服务，填 API Key、默认模型 ID | 使用 OpenAI Responses API |
| [Gemini](connections.md#gemini) | 启用模型服务，保存 Google AI Studio 的 API Key，从目录选择默认模型并再次保存 | 使用 Gemini Developer API，服务地址固定 |
| Kimi | 启用模型服务，核对 Moonshot 地址，填 Key、模型 ID | 使用 Chat Completions |
| DSH | 填兼容服务的地址、Key 和模型 ID。本机服务可点「使用本机 8822」 | 仅在已授权回环地址允许 HTTP。远程服务使用 HTTPS |

个人版手动操作的权限跟随 Jira 和 GitLab Token，无需额外开启写入或配置项目白名单。要保持只读，请使用只读账号或令牌。详见[工作台操作指南](jira-desk.md)。

点「保存并应用」。网页会将字段写入本机 `.env` 并自动重载服务。首次保存后用 `seal` 和刚设置的口令登录。Key、令牌和口令在该文件中按明文保存，适合仅本人可读的目录。页面只显示凭据保存状态，留空保留原值，点「移除」后保存可清除。更换服务地址时需更新对应凭据。系统环境变量优先于文件，锁定的字段由启动环境管理。手动编辑文件后需重新启动。曾在聊天中贴出的密钥请先轮换。

## 项目、人员和模型

1. 进入[项目管理](http://127.0.0.1:3000/?view=connections&setup=projects)。现场项目为 `FEL2WD`，新 Fix 使用 `FMS` 项目的 Task 类型。工作项直接使用代码仓库，默认 `project-code/pof/fms`。若 GitLab 确认该路径是群组，改选具体项目，如 `project-code/pof/fms/task_executor`。归档仓为 `project-hub/pof`。需要模型的项目在此打开「允许使用外部模型」并保存。
2. 进入[FMS 人员](http://127.0.0.1:3000/?view=connections&setup=people)，核对名单来源、时间及有指派人员，勾选后补齐角色、GitLab 用户名和飞书 open_id。「全选结果」和「取消勾选」只影响当前筛选范围。首次接入和新增项目默认选择 FMS 全部活跃成员，已保存的自选名单保持不变。保存后按已选成员查询，改变人员范围会切换到对应台账。
3. 回到本机配置的供应商页，点「从已保存的服务获取模型」可读取模型目录。也可以手填同一供应商的其他授权 ID。到「配置中心 → 模型管理」核对档案，旧档案可点下方已授权的 ID 切换，保留原档案名称、计价和路由引用。
4. 在「模型路由」配置项目和任务的首选、备用顺序。进入[连接管理中心](http://127.0.0.1:3000/?view=connections)点对应供应商的「测试连接」，核对模型是否在目录中。若需验证生成能力，在「问 Seal」中手动选择该模型，提交一条脱敏问题并确认。也可在「评测中心」对照模型的意图判断。
5. 在「事项列表」手动查询成员台账。英国 POF 项目以伦敦时间 2026-12-10 为采集起点。可开启「启动时核验事项采集」，每次启动或重新接入 Jira 时将按已选人员做两轮只读采集和去重对照，回读一条样本，若有未完成项则起草本地跟进记录。该选项默认关闭。

FMS 活跃成员来自 Jira 组目录。英国 POF 团队模式另用以下查询标记有过指派的成员，只取项目和经办人。无指派的活跃成员仍在候选中。若只有经办人查询权限，页面会标记名单不完整。

```jql
project = "FEL2WD" AND assignee in (membersOf(FMS)) ORDER BY id ASC
```

## 使用文件直接配置

也可以在 `start.py` 所在目录编辑 `.env`，字段见[环境模板](../.env.example)。以下示例适用于使用英国 POF 自动发现的本机入口。先补齐口令和令牌。模型的 ID 以服务实际返回值为准。

```dotenv
SEAL_ACCESS_KEY=
SEAL_POF_TEAM=true
SEAL_JIRA_TOKEN=
SEAL_POF_VERIFY=false
SEAL_POF_TYPES=[]
SEAL_GITLAB_URL=https://fde.westwell.cc
SEAL_GITLAB_TOKEN=
SEAL_FEISHU_APP_ID=
SEAL_FEISHU_APP_SECRET=
SEAL_FEISHU_SEND_ENABLED=false
SEAL_MODEL_ENABLED=true
SEAL_OPENAI_KEY=
SEAL_OPENAI_MODEL=
SEAL_KIMI_URL=https://api.moonshot.cn/v1
SEAL_KIMI_KEY=
SEAL_KIMI_MODEL=
SEAL_DSH_URL=http://127.0.0.1:8822/v1
SEAL_DSH_ALLOW_LOOPBACK=true
SEAL_DSH_KEY=
SEAL_DSH_MODEL=
```

- 使用 POF 自动发现时，`SEAL_POF_TEAM=true` 会让本机入口以真实团队模式运行。保持 `SEAL_MODE` 缺省或模板原值。已有完整手工 Jira Cloud 或 Data Center 配置的用户可沿用 `SEAL_MODE=jira`，由原配置控制账号、人员和类型范围。
- 如果 Jira 使用特殊事项类型，在「指定事项类型 ID」逐行填写数字，或设置 `SEAL_POF_TYPES=["101","102"]`。若核验失败，检查公司网络、令牌和项目浏览权限。修复后可在本机配置里重新连接。
- 已配置的模型可被问答、事项处理、工作流和评测按各自规则调用。可在[模型路由指南](model-routing.md)了解实际生效的任务和预演范围。

[安装说明](../README.md) · [连接管理](connections.md) · [工作流业务节点](business-workflow.md)
