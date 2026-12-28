"""Fixed, scoped business tools. Never accept a host, query or chat ID from a graph."""

import hashlib
import json
import re
from urllib.parse import quote

import httpx

from .connections import APP_URL, host
from .contracts import Problem
from .sources import JiraCloudSource

MESSAGES = "https://open.feishu.cn/open-apis/im/v1/messages"


def repositories(scope, project):
    return [
        r
        for r in project.code_repos
        if scope.personal or scope.mode == "fixture" or r in scope.allowed_gitlab_projects
    ]


def destination(scope, catalog):
    if scope.mode == "fixture":
        return "示例项目群（仅模拟）", ""
    if scope.project != "FEL2WD" or scope._board_site:
        return "", "当前项目仅允许只读核验与本地处理，未开通真实通知"
    if not scope.feishu_send_enabled:
        return "", "真实飞书通知已关闭，请启用发送开关或移除通知节点"
    chat = scope.feishu_chat_id
    if (
        not chat
        or chat not in scope.allowed_feishu_chats
        or not scope.feishu_chat_name.strip()
        or not scope.feishu_app_id
        or not scope.feishu_app_secret
    ):
        return "", "请配置飞书自建应用、群名称与获授权的目标群"
    if "feishu" in catalog.paused_connections:
        return "", "飞书连接已暂停"
    return f"{scope.feishu_chat_name} · {chat}", ""


def check_scope(scope, catalog, kind, step):
    project = catalog.project(scope.project)
    if (
        scope.mode != "jira"
        or scope.project not in scope.allowed_jira_projects
        or not scope.access_key
    ):
        raise Problem(403, "此项目没有外部工具权限")
    if kind in catalog.paused_connections:
        raise Problem(403, "此连接已暂停")
    if kind in ("jira", "feishu") and "jira" in catalog.paused_connections:
        raise Problem(403, "请恢复 Jira 连接并显式授权现场项目")
    if kind == "jira" and step.recipient != host(scope.jira_url):
        raise Problem(403, "Jira 实例已更改")
    if kind == "gitlab" and (
        not scope.gitlab_token
        or not scope.gitlab_url
        or step.repo not in repositories(scope, project)
        or not step.iid
        or step.recipient != host(scope.gitlab_url)
    ):
        raise Problem(403, "请核对 GitLab 连接、Token 权限和项目代码仓")
    if kind == "feishu":
        to, reason = destination(scope, catalog)
        if reason or step.recipient != to:
            raise Problem(403, reason or "接收群已变化，请重新发起")


def notification(step):
    return step.fields["事项"] + "\n" + step.fields["正文"]


def fingerprint(scope, step):
    return hashlib.sha256(
        json.dumps(
            [scope.jira_url.rstrip("/"), scope.feishu_chat_id, notification(step)],
            ensure_ascii=False,
        ).encode()
    ).hexdigest()


def data(response):
    if response.status_code != 200:
        raise Problem(502, "服务响应异常，请检查目标、权限与连接配置")
    value = response.json()
    if not isinstance(value, dict):
        raise Problem(502, "无法核验服务响应")
    return value


class JiraChanged(Problem):
    """Approval cannot be carried across a real business change."""


def read_jira(client, scope, item, external_id):
    dc = scope.jira_auth_mode == "bearer"
    token = scope.jira_token.get_secret_value()
    endpoint = "/rest/api/2/issue/" if dc else "/rest/api/3/issue/"
    result = data(
        client.get(
            scope.jira_url.rstrip("/") + endpoint + quote(item.key, safe=""),
            params={"fields": "summary,status,priority,assignee,created,issuetype,project"},
            headers={"Authorization": "Bearer " + token} if dc else {},
            auth=None if dc else (scope.jira_account, token),
        )
    )
    fields = result["fields"]
    if (
        str(result["id"]) != external_id
        or result["key"] != item.key
        or fields["project"]["key"] != scope.project
    ):
        raise Problem(409, "Jira 实际编号、项目或内部 ID 不匹配，请核对原单。")
    account = (fields.get("assignee") or {}).get("name" if dc else "accountId")
    if account not in scope.people:
        raise Problem(409, "负责人已变更或未分配，请先核对项目成员范围。")
    if not scope._any_jira_type and str(fields["issuetype"]["id"]) not in scope.kinds:
        raise Problem(409, "当前事项类型已超出查询范围。")
    return JiraCloudSource(scope).parse({**result, "id": str(result["id"])})


def verify_jira(client, scope, item, external_id):
    fresh = read_jira(client, scope, item, external_id).fact
    # Same immutable issue ID. Search and detail can differ in timestamp precision,
    # URL spelling and whitespace. Compare the inputs that drive the actual workflow.
    labels = {
        "title": "标题",
        "assignee": "负责人",
        "status": "状态",
        "category": "状态",
        "priority": "优先级",
        "rank": "优先级",
        "type": "类型",
    }
    changed = dict.fromkeys(
        label
        for key, label in labels.items()
        if getattr(fresh, key).strip() != getattr(item, key).strip()
    )
    if changed:
        raise JiraChanged(
            409, f"{item.key} 的{'、'.join(changed)}已变化。请刷新此事项，用新快照重新运行。"
        )
    return f"已核验 {item.key} · {item.status} · {item.priority}优先级，现场信息与快照一致。"


def verify_mr(client, scope, item, step):
    base = scope.gitlab_url.rstrip("/")
    url = f"{base}/api/v4/projects/{quote(step.repo, safe='')}/merge_requests/{step.iid}"
    mr = data(client.get(url, headers={"PRIVATE-TOKEN": scope.gitlab_token.get_secret_value()}))
    if (
        type(mr["iid"]) is not int
        or mr["iid"] != step.iid
        or mr["web_url"] != f"{base}/{step.repo}/-/merge_requests/{step.iid}"
        or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", mr["sha"])
        or mr["state"] not in ("opened", "merged", "closed", "locked")
    ):
        raise Problem(409, "无法确认仓库、MR 编号、状态或 head SHA")
    reference = rf"(?<![a-zA-Z0-9_-]){re.escape(item.key)}(?![a-zA-Z0-9_-])"
    cited = re.search(
        reference, (mr.get("title") or "") + "\n" + (mr.get("description") or ""), re.IGNORECASE
    )
    if not cited and not step.manual_mr:
        raise Problem(409, "MR 标题或描述未明确提及当前事项编号，无法核实关联")
    step.mr_state = mr["state"]
    step.head_sha = mr["sha"]
    provenance = "手动指定" if step.manual_mr else "文本匹配"
    return f"{provenance} · {step.repo} !{step.iid} · {step.mr_state} · head {mr['sha']}"


def feishu(response):
    value = data(response)
    if type(value.get("code")) is not int or value["code"] != 0:
        raise Problem(502, "飞书未确认请求成功")
    return value


def send(client, scope, step, begin, remember):
    auth = feishu(
        client.post(
            APP_URL,
            json={
                "app_id": scope.feishu_app_id.get_secret_value(),
                "app_secret": scope.feishu_app_secret.get_secret_value(),
            },
        )
    )
    token = auth["tenant_access_token"]
    if not isinstance(token, str) or not token.strip():
        raise Problem(502, "无法验证飞书应用身份")
    headers = {"Authorization": "Bearer " + token}
    text = notification(step)
    begin()
    if not step.message_id:
        result = feishu(
            client.post(
                MESSAGES,
                params={"receive_id_type": "chat_id"},
                headers=headers,
                json={
                    "receive_id": scope.feishu_chat_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": text}, ensure_ascii=False),
                    "uuid": fingerprint(scope, step)[:40],
                },
            )
        )["data"]
        if not re.fullmatch(r"om_[a-zA-Z0-9_-]{1,125}", result["message_id"]):
            raise Problem(502, "飞书消息编号无法核验")
        step.message_id = result["message_id"]
        remember()
    items = feishu(client.get(MESSAGES + "/" + step.message_id, headers=headers))["data"]["items"]
    if (
        len(items) != 1
        or items[0]["message_id"] != step.message_id
        or items[0]["chat_id"] != scope.feishu_chat_id
        or items[0].get("deleted")
        or items[0]["msg_type"] != "text"
        or json.loads(items[0]["body"]["content"])["text"] != text
    ):
        raise Problem(502, "消息读回不一致")
    return "已读回飞书消息，群、编号与正文一致 · " + step.message_id


def execute(scope, transport, item, external_id, kind, step, recheck, remember, mr):
    """Once POST may have left this process, any ambiguity stops the run."""
    sending = bool(step.message_id)

    def begin():
        nonlocal sending
        recheck()
        sending = True

    try:
        with httpx.Client(
            transport=transport,
            timeout=scope.request_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            if kind == "gitlab":
                return verify_mr(client, scope, item, step)
            if not step.message_id:
                verified = verify_jira(client, scope, item, external_id)
                if kind == "jira":
                    return verified
                if mr:
                    current = mr.model_copy()
                    verify_mr(client, scope, item, current)
                    if (current.head_sha, current.mr_state) != (mr.head_sha, mr.mr_state):
                        raise Problem(409, "MR 状态或 head SHA 已改变，未发送。请重新核验。")
            return send(client, scope, step, begin, remember)
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
        Problem,
    ) as e:
        if sending:
            raise Problem(503, "飞书结果未知，请先对账。Seal 不会自动重发。") from None
        if kind == "feishu" and not isinstance(e, Problem):
            raise Problem(502, "通知前置核验未完成，未发出消息。") from None
        if isinstance(e, Problem):
            raise
        if isinstance(e, httpx.TimeoutException):
            raise Problem(503, "查询超时，结果未知。请核实后重新发起。") from None
        raise Problem(502, "查询失败，请核对权限、字段和服务连接") from None
