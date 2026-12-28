# Seal 开发接续摘要

当前版本 0.12.1。详细设计见[架构](architecture.md)，日常操作见[Jira 工作台](jira-desk.md)，早期设计文档中的计划以当前代码和测试为准。

## 用户常用路径

- Mac 源码与部署目录为 `~/Project/FDE/DD/SealCode`。运行 `bash "$HOME/Project/FDE/DD/SealCode/scripts/Seal.command"` 快进 GitHub main 并启动完整服务。首次从同级 Seal0.8.0 导入，凭据留在本机。端口默认 3000。
- 首页默认按各项目已选成员统计近三个自然日新建的 Jira，可重选起止日。工作台、Fix 和单项目查询共用 Dates.tsx，按创建日或更新日分别查询。FMS 组是人员候选来源。点击标题查看详情，点击「处理」进入原有手动或模型辅助工作流。右上角「待我处理」汇总本地草稿与流程待办。
- 英国 POF 的现场缺陷在 FEL2WD。先核验当前账号，再建立与原单双向关联的 FMS Bugfix。可评论、转派、设置单个 Fix Version，人工核实前置条件后流转。单独的 FMS Fix 视图按更新时间和版本统计。其他现场项目保持只读。
- GitLab 工作项直接放代码仓，例如 `project-code/pof/fms`。一个 Bugfix 对应一个工作项，可有多个模块和跨仓 MR。版本确认后再关联 Milestone。文档仓为 `project-hub/pof`。

## 代码与边界

- React、TypeScript、Vite、Ant Design 前端位于 `apps/web`。FastAPI、SQLAlchemy、Alembic 后端位于 `backend`。单人使用，默认 SQLite。启动时自动升级数据库。
- `local.py` 配置全局连接，`preferences.py` 收窄项目成员，`routing.py` 管理模型选择。已支持 DSH、Kimi、OpenAI 和 Gemini。代码任务约定使用 kimi_pro，模型不决定业务状态。
- `recent.py` 负责近期汇总。`jira_desk.py` 读取详情、关联和可选项。`jira_changes.py` 绑定预览、授权、去重和读回。写入开关默认关，确认 30 分钟内有效，重启后失效。UNKNOWN 仅对账。Jira DONE 永远只读。
- `flows.py` 与 `studio.py` 分别执行快捷处理和可视化流程。流程和模型没有 Jira 写入口。飞书发送独立开关并逐次确认。
- 下一步优先核验企业实例的链接方向、必填字段和流转权限，再做 GitLab 工作项查重、建立关联与只读预览。MR 代码评审、提测、封板、归档和定时执行尚未贯通。

## 验证

修改 API 后运行 `make schema`，然后 `make check` 与 `make e2e`。更新时同步预构建的 `apps/web/dist`。真实业务验收与模拟测试分开记录。
