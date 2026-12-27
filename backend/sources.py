"""Both sources implement the same page protocol. No business write methods."""

from datetime import date, datetime, time, timedelta
from typing import Protocol

import httpx

from .contracts import Fact, Query
from .domain import Page, ReadFailure, Row
from .settings import Settings


class Source(Protocol):
    def fetch(self, query: Query, cursor: str | None, cutoff: float) -> Page: ...


# Day offset, kind, person, status, priority. Non-production identifiers.
DEMO = [
    (0, "航班列表切换日期后筛选条件丢失", "1", "chen", "todo", "high"),
    (0, "支持批量导出航班运行数据", "2", "shen", "doing", "high"),
    (0, "优化航班详情页加载速度", "3", "li", "doing", "medium"),
    (0, "修复时区转换导致的计划时间偏差", "1", "lin", "done", "medium"),
    (0, "增加异常航班状态提醒", "2", "su", "todo", "low"),
    (1, "航班动态看板数据刷新异常", "1", "shen", "doing", "high"),
    (1, "完善航班计划导入校验规则", "3", "lin", "done", "medium"),
    (2, "新增机位冲突检查提示", "2", "chen", "todo", "medium"),
    (2, "多语言环境下表格列宽错位", "1", "li", "done", "low"),
    (2, "梳理机场基础数据映射关系", "3", "su", "doing", "medium"),
    (2, "移动端详情页滚动位置异常", "1", "chen", "done", "low"),
    (3, "运行日志增加用户操作来源", "2", "lin", "doing", "low"),
    (3, "更新 POF 接口字段说明", "3", "li", "todo", "medium"),
    (3, "优化每日航班统计口径", "2", "shen", "todo", "medium"),
    (4, "修复重复提交航班计划的问题", "1", "chen", "doing", "high"),
    (4, "增加执行进度导出选项", "2", "su", "done", "low"),
    (4, "联调地面保障消息订阅", "3", "li", "doing", "medium"),
    (4, "调整机型筛选器默认选项", "3", "shen", "done", "low"),
    (4, "重新登录后工作区未恢复", "1", "lin", "todo", "medium"),
    (5, "同步机场三字码配置", "3", "su", "done", "low"),
    (5, "到达航班详情补充航站楼字段", "2", "shen", "doing", "medium"),
    (6, "导出报表缺少机型字段", "1", "li", "done", "low"),
    (6, "支持自定义列表展示字段", "2", "chen", "doing", "medium"),
    (6, "排查历史航班重复记录", "1", "lin", "todo", "low"),
]
CATEGORIES = {"todo": "待处理", "doing": "进行中", "done": "已完成"}
LEVELS = {"high": "高", "medium": "中", "low": "低"}


class FixtureSource:
    def __init__(self, cfg: Settings):
        self.cfg = cfg

    def fetch(self, query, cursor, cutoff):
        cfg = self.cfg
        anchor = datetime.fromtimestamp(cutoff, cfg.tz)
        rows = []
        for i, (days, title, kind, person, status, rank) in enumerate(DEMO):
            if cfg._fixture_people is not None:
                members = sorted(cfg.people)
                person = members[i % len(members)]
            day = anchor.date() - timedelta(days=days)
            if not query.start <= day <= query.through:
                continue
            if kind not in (query.kinds or cfg.kinds) or person not in (
                query.assignees or cfg.people
            ):
                continue
            # Stable within the demo day, including a manual repeat or restart.
            at = datetime.combine(day, time(17 - i % 6, (42 - i * 13) % 60), cfg.tz)
            if not days:
                floor = datetime.combine(day, time.min, cfg.tz)
                at = max(
                    floor,
                    min(
                        at,
                        anchor.replace(minute=0, second=0, microsecond=0)
                        - timedelta(minutes=17 + i * 42),
                    ),
                )
            ident = str(1842 + (anchor.date() - date(2026, 12, 24)).days * 24 - i)
            if ident.startswith("-"):
                ident = str(10000000 + int(ident))
            fact = Fact(
                key=f"{cfg.project}-{ident}",
                title=title,
                type=cfg.kinds[kind],
                status=CATEGORIES[status],
                category=status,
                priority=LEVELS[rank],
                rank=rank,
                assignee=cfg.people[person],
                created_at=at,
                url=None,
            )
            rows.append(Row("fixture-" + ident, cfg.project, kind, person, fact))
        start = int(cursor or 0)
        size = min(cfg.page_size, 8)
        end = start + size
        return Page(rows[start:end], str(end) if end < len(rows) else None)


class JiraCloudSource:
    """Enhanced JQL search, GET only. The local predicate handles business timezones."""

    def __init__(self, cfg: Settings, transport=None):
        self.cfg = cfg
        self.transport = transport

    def params(self, query, cursor):
        c = self.cfg
        people = ",".join(f'"{p}"' for p in sorted(query.assignees or c.people))
        kinds = ",".join(sorted(query.kinds or c.kinds))
        clauses = []
        if kinds:
            clauses.append(f"issuetype in ({kinds})")
        if query.issue_key:
            clauses.append(f'key = "{query.issue_key}"')
        if not self.group_search(query):
            clauses.append(f"assignee in ({people})")
        if c.uses_fms:
            owner = f'assignee = "{c.jira_account}" OR ' if c._team else ""
            clauses.append(f"({owner}assignee in (membersOf(FMS)))")
        extra = " AND ".join(clauses) + " AND "
        return self._params(query, cursor, c.project, extra)

    def group_search(self, query):
        # Large FMS lists can exceed proxy GET limits. Still enforce the selected IDs locally.
        return (
            self.cfg.uses_fms
            and sum(len(k) + 8 for k in (query.assignees or self.cfg.people)) > 4000
        )

    def _params(self, query, cursor, project, extra=""):
        c = self.cfg
        # JQL date literals use the Jira account timezone. Widen and trim locally.
        lo = query.start - timedelta(days=2)
        hi = query.through + timedelta(days=3)
        if c._jira_zone:
            from .domain import window

            lo, hi = [
                t.astimezone(c._jira_zone).strftime("%Y-%m-%d %H:%M") for t in window(query, c)
            ]
        jql = (
            f'project = "{project}" AND {extra}'
            f'created >= "{lo}" AND created < "{hi}" ORDER BY created DESC, id DESC'
        )
        params = {
            "jql": jql,
            "maxResults": c.page_size,
            "fields": "summary,status,priority,assignee,created,issuetype,project",
        }
        if cursor:
            params["nextPageToken"] = cursor
        return params

    def fetch(self, query, cursor, cutoff):
        from .domain import validate_scope

        c = self.cfg
        validate_scope(query, c)
        dc = c.jira_auth_mode == "bearer"
        if dc and c.project not in c.allowed_jira_projects:
            raise ReadFailure("项目不在授权范围")
        return self._page(self.params(query, None if dc else cursor), cursor, self.parser(query))

    def _page(self, params, cursor, parse):
        c = self.cfg
        dc = c.jira_auth_mode == "bearer"
        headers = {"Accept": "application/json"}
        try:
            previous_total = None
            if dc:
                headers["Authorization"] = "Bearer " + c.jira_token.get_secret_value()
                params["startAt"] = 0
                if cursor:
                    params["startAt"], previous_total = map(int, cursor.split(":"))
                    if not 0 < params["startAt"] < previous_total:
                        raise ReadFailure("无效的 Data Center 分页位置")
            with httpx.Client(
                transport=self.transport,
                timeout=c.request_timeout_seconds,
                follow_redirects=False,
                auth=None if dc else (c.jira_account, c.jira_token.get_secret_value()),
            ) as client:
                response = client.get(
                    c.jira_url.rstrip("/")
                    + ("/rest/api/2/search" if dc else "/rest/api/3/search/jql"),
                    params=params,
                    headers=headers,
                )
            if response.status_code in (401, 403):
                raise ReadFailure("Jira 身份或项目权限无效")
            if response.status_code != 200:
                raise ReadFailure(
                    "Jira 暂时不可用",
                    response.status_code in (408, 429) or response.status_code >= 500,
                )
            data = response.json()
            issues = data["issues"]
            token = data.get("nextPageToken")
            if (
                not isinstance(issues, list)
                or data.get("warningMessages")
                or data.get("errorMessages")
            ):
                raise ReadFailure()
            rows = [row for issue in issues if (row := parse(issue)) is not None]
            if dc:
                start, total = data["startAt"], data["total"]
                if (
                    type(start) is not int
                    or type(total) is not int
                    or (previous_total is not None and total != previous_total)
                    or start != params["startAt"]
                    or start + len(issues) > total
                    or (not issues and start != total)
                ):
                    raise ReadFailure("无法确认 Data Center 分页边界")
                end = start + len(issues)
                return Page(
                    rows,
                    f"{end}:{total}" if end < total else None,
                )
            if token is not None and (not isinstance(token, str) or not token or len(token) > 8192):
                raise ReadFailure()
            if (not token and data.get("isLast") is not True) or (
                token and data.get("isLast") is True
            ):
                raise ReadFailure("无法确认 Jira 分页边界")
            return Page(rows, token)
        except httpx.HTTPError:
            raise ReadFailure("Jira 连接失败或超时", True) from None
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ReadFailure() from None

    def parser(self, query, *, board=False):
        if not board and not self.group_search(query):
            return self.parse
        selected = set(query.assignees or self.cfg.people)
        identity = "name" if self.cfg.jira_auth_mode == "bearer" else "accountId"

        def filtered(issue):
            fields = issue["fields"]
            if fields["project"]["key"] != self.cfg.project or not issue["key"].startswith(
                self.cfg.project + "-"
            ):
                raise ReadFailure("项目标识不一致，已隔离此项目")
            if (fields["assignee"] or {}).get(identity) not in selected:
                return None
            if (
                board
                and not self.cfg._any_jira_type
                and str(fields["issuetype"]["id"]) not in self.cfg.kinds
            ):
                return None
            return self.parse(issue)

        return filtered

    def parse(self, issue):
        fields = issue["fields"]
        owner = fields["assignee"]["name" if self.cfg.jira_auth_mode == "bearer" else "accountId"]
        kind = str(fields["issuetype"]["id"])
        label = fields["issuetype"]["name"] if self.cfg._any_jira_type else self.cfg.kinds[kind]
        return self._row(issue, kind, owner, label, self.cfg.people[owner])

    def _row(self, issue, kind, owner, type_name, assignee):
        fields = issue["fields"]
        stat = fields["status"]
        cat = {"new": "todo", "indeterminate": "doing", "done": "done"}[
            stat["statusCategory"]["key"]
        ]
        priority = fields.get("priority") or {}
        level = priority.get("name", "未设置")
        rank = {
            "highest": "high",
            "high": "high",
            "medium": "medium",
            "low": "low",
            "lowest": "low",
            "高": "high",
            "中": "medium",
            "低": "low",
        }.get(level.lower(), "other")
        fact = Fact(
            key=issue["key"],
            title=fields["summary"],
            type=type_name,
            status=stat["name"],
            category=cat,
            priority=level,
            rank=rank,
            assignee=assignee,
            created_at=fields["created"],
            url=self.cfg.jira_url.rstrip("/") + "/browse/" + issue["key"],
        )
        return Row(issue["id"], fields["project"]["key"], kind, owner, fact)
