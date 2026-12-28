"""One explicit GitLab Issue per Jira record. Never send Jira credentials to GitLab."""

import re
from urllib.parse import quote

import httpx

from .contracts import Problem
from .jira_desk import digest, numeric


def client(desk):
    cfg = desk.cfg
    if not desk.gitlab:
        raise Problem(403, "请配置 GitLab 地址、Token 并恢复连接。")
    return httpx.Client(
        base_url=cfg.gitlab_url.rstrip("/") + "/api/v4/",
        headers={"PRIVATE-TOKEN": cfg.gitlab_token.get_secret_value()},
        timeout=cfg.request_timeout_seconds,
        transport=desk.client_transport,
        trust_env=False,
        follow_redirects=False,
    )


def read(api, path, **params):
    response = api.get(path, params=params)
    if response.status_code != 200:
        raise Problem(
            403 if response.status_code in (401, 403, 404) else 502,
            "GitLab 读取失败，请核对 Token、目标仓库及访问权限。",
        )
    return response


def item_url(desk, proof):
    return f"{desk.cfg.gitlab_url.rstrip('/')}/{proof['repo']}/-/issues/{numeric(proof['iid'])}"


def find(api, project, key):
    # Check open and closed issues. If search is incomplete we cannot rule out duplicates.
    result = read(
        api,
        f"projects/{project}/issues",
        search=key,
        **{"in": "title"},
        scope="all",
        state="all",
        per_page=100,
    )
    issues = result.json()
    if not isinstance(issues, list) or result.headers.get("x-next-page") or len(issues) >= 100:
        raise Problem(409, "GitLab 查询未覆盖全部结果，请先人工核对该 Jira 编号。")
    reference = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(key)}(?![A-Za-z0-9_-])", re.IGNORECASE)
    return [i for i in issues if reference.search(i["title"])]


def plan(desk, item, edit, proof):
    repo = edit.repo.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", repo) or any(
        p in {".", ".."} for p in repo.split("/")
    ):
        raise Problem(422, "请填写 GitLab 仓库路径，例如 group/project。")
    if item.work_item:
        raise Problem(409, "此 Jira 已关联 GitLab 工作项。")
    title = f"[{item.key}] {edit.title.strip()}"
    if not edit.title.strip() or len(title) > 255 or not title.isprintable():
        raise Problem(422, "请填写单行标题，含 Jira 编号最多 255 字。")
    payload = {"title": title, "description": "Jira · " + item.url}
    try:
        with client(desk) as api:
            actor = read(api, "user").json()
            target = read(api, "projects/" + quote(repo, safe="")).json()
            project = numeric(target["id"])
            if target["path_with_namespace"] != repo:
                raise Problem(409, "GitLab 返回的仓库与选择不一致。")
            matches = find(api, project, item.key)
            if matches:
                raise Problem(
                    409,
                    f"目标仓已有包含 {item.key} 的工作项 #{numeric(matches[0]['iid'])}，请先核对。",
                )
            proof.update(
                repo=repo,
                project=project,
                git_actor=numeric(actor["id"]),
                site=digest(desk.cfg.gitlab_url.rstrip("/")),
                content=digest(title, payload["description"]),
            )
            lines = [
                f"GitLab · {desk.cfg.gitlab_url.rstrip('/')}/{repo}",
                "提交账号　@" + actor["username"],
                "创建 Issue　" + title,
                payload["description"],
            ]
            return lines, f"projects/{project}/issues", payload
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise Problem(502, "GitLab 预检失败，请核对服务地址、权限和连接。") from None


def verify(desk, key, proof):
    if proof["site"] != digest(desk.cfg.gitlab_url.rstrip("/")):
        return False
    with client(desk) as api:
        project = proof["project"]
        if "iid" not in proof:
            matches = find(api, project, key)
            if len(matches) != 1:
                return False
            proof["iid"] = numeric(matches[0]["iid"])
        issue = read(api, f"projects/{project}/issues/{numeric(proof['iid'])}").json()
        return (
            numeric(issue["project_id"]) == project
            and numeric(issue["iid"]) == proof["iid"]
            and numeric(issue["author"]["id"]) == proof["git_actor"]
            and issue["web_url"] == item_url(desk, proof)
            and digest(issue["title"], issue["description"]) == proof["content"]
        )
