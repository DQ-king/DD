# Seal 开发接续摘要

当前版本 0.15.0。读代码和动手练习见[Agent 开发导读](agent-code-guide.md)。详细设计见[架构](architecture.md)，日常操作见[Jira 工作台](jira-desk.md)，早期设计文档中的计划以当前代码和测试为准。

## 用户常用路径

- Mac 源码与部署目录为 `~/Project/FDE/DD/SealCode`。运行 `bash "$HOME/Project/FDE/DD/SealCode/scripts/Seal.command"` 快进 GitHub main 并启动完整服务。首次从同级 Seal0.8.0 导入，凭据留在本机。端口默认 3000。
- 首页默认按各项目已选成员统计近三个自然日新建的 Jira，可重选起止日。工作台、Fix 和单项目查询共用 Dates.tsx，按创建日或更新日分别查询。FMS 组是人员候选来源。点击标题查看详情，点击「处理」进入原有手动或模型辅助工作流。右上角「待我处理」汇总本地草稿与流程待办。
- 英国 POF 的现场项目是 FEL2WD。各现场项目均可从原单直接创建 FMS Task 和 Issue Links。工作台统计新 Task 及历史 Bugfix。本机 Data Center 默认合并成员关联与 `SEAL_FIX_REPORTER=qiang.deng` 报告的任务，未关联现场项目的任务在全部项目或 FMS 范围可查。可以评论、改负责人、设置版本、按 Jira 返回的流转 ID 手动改状态。
- 个人版手动操作跟随 Jira / GitLab Token 权限。已选成员只决定汇总范围。GitLab 可从 Jira 详情预览并在代码仓创建 Issue，例如 `project-code/pof/fms`。文档仓为 `project-hub/pof`。

## 代码与边界

- React、TypeScript、Vite、Ant Design 前端位于 `apps/web`。FastAPI、SQLAlchemy、Alembic 后端位于 `backend`。单人使用，默认 SQLite。启动时自动升级数据库。
- `local.py` 配置全局连接，`preferences.py` 收窄项目成员，`routing.py` 管理模型选择。已支持 DSH、Kimi、OpenAI 和 Gemini。代码任务约定使用 kimi_pro，模型不决定业务状态。
- `recent.py` 负责近期汇总。`jira_desk.py` 读取详情、关联和可选项。`jira_changes.py` 绑定预览、授权、去重和读回。`gitlab_items.py` 负责 GitLab Issue 查重、预览与读回。确认 30 分钟内有效，重启后失效。UNKNOWN 仅对账。模型不能提交 Jira 或 GitLab 写入。完成状态需要本人单独确认。
- `flows.py` 与 `studio.py` 分别执行快捷处理和可视化流程。[工作流](workflow-guide.md)支持精简至两步、替换节点、移除模板并保留历史、同项目每批 2 至 30 条。个人版手动指定 MR，飞书发送前核验 Jira 和已读取的 MR，真实字段变化时可单条刷新重开。个人版 [工作台操作节点](desk-nodes.md)由 `studio_desk.py` 对接既有表单，确认绑定运行、版本和节点，通过 `JiraChange` 对账。处理摘要由本地代码汇总上游证据。飞书发送独立开关并逐次确认。
- 下一步优先核验企业实例的链接方向、必填字段和流转权限，再补充 GitLab 存量工作项绑定和 Milestone 关联。MR 代码评审、提测、封板、归档和定时执行尚未贯通。

## 验证

修改 API 后运行 `make schema`，然后 `make check` 与 `make e2e`。更新时同步预构建的 `apps/web/dist`。真实业务验收与模拟测试分开记录。
