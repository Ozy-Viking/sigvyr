#!/usr/bin/env python3
"""Bidirectional OneDev/GitHub issues, labels, milestones, assignees, and PRs.

Read-only by default; pass --apply to write changes to both platforms.
"""

import argparse
import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from sync_transport import API, ClientError, Git, State, SyncError

ONEDEV = "https://onedev.hankin.io"
PROJECT = "rust/sigvyr"
PROJECT_ID = 33
ONEDEV_ACTOR = {"id": 14, "name": "github"}
GITHUB = "Ozy-Viking/sigvyr"
SIDES = ("od", "gh")

# Map OneDev login names to GitHub login names for bidirectional assignee sync.
USER_MAP = {"ozy-viking": "Ozy-Viking"}
ONEDEV_USER_IDS = {"ozy-viking": 1}

# OneDev issue Type values <-> GitHub label names.
# "Task" is OneDev's fallback default when no specific type label is set on GitHub.
ISSUE_TYPE_TO_GH = {
    "Bug": "bug",
    "Documentation": "documentation",
    "New Feature": "enhancement",
    "Improvement": "improvement",
    "Refactor": "refactor",
    "Performance": "performance",
    "Build Failed": "build-failed",
    "Security": "security",
    "Incident": "incident",
    "Technical Debt": "technical-debt",
    "Dependency Update": "dependencies",
    "Infrastructure": "infrastructure",
    "Testing": "testing",
    "Support Request": "question",
    "Research": "research",
    "Compliance": "compliance",
}
GH_TO_ISSUE_TYPE = {v: k for k, v in ISSUE_TYPE_TO_GH.items()}

# Single-value OneDev fields <-> GitHub scoped labels.
# Default values (Normal / Minor / Medium) omit the GitHub label for a 1-to-1 bijection.
DEFAULT_PRIORITY = "Normal"
PRIORITY_TO_GH = {
    "Minor": "priority:minor",
    "Major": "priority:major",
    "Critical": "priority:critical",
}
GH_TO_PRIORITY = {v: k for k, v in PRIORITY_TO_GH.items()}

DEFAULT_SEVERITY = "Minor"
SEVERITY_TO_GH = {
    "Cosmetic": "severity:cosmetic",
    "Major": "severity:major",
    "Critical": "severity:critical",
}
GH_TO_SEVERITY = {v: k for k, v in SEVERITY_TO_GH.items()}

DEFAULT_COMPLEXITY = "Medium"
COMPLEXITY_TO_GH = {
    "Trivial": "complexity:trivial",
    "Small": "complexity:small",
    "Large": "complexity:large",
    "Epic": "complexity:epic",
}
GH_TO_COMPLEXITY = {v: k for k, v in COMPLEXITY_TO_GH.items()}

BREAKING_CHANGE_LABEL = "breaking-change"

# OneDev issue states <-> GitHub native issue status (Backlog/Todo/In progress/
# In review, closed as Done/Not planned/Duplicate). GitHub has no "Blocked", so
# OneDev "Blocked" is treated as equivalent to "In Progress" and never overwritten
# by it. Sync compares the canonical (left-hand) OneDev names below.
OD_STATE_CANONICAL = {"Blocked": "In Progress"}
STATE_TO_GH_STATUS = {
    "Open": "Todo",
    "In Progress": "In progress",
    "In Review": "In review",
}
GH_STATUS_TO_STATE = {
    "Backlog": "Open",
    "Todo": "Open",
    "In progress": "In Progress",
    "In review": "In Review",
    "Done": "Closed",
    "Not planned": "Not Planned",
    "Duplicate": "Duplicate Issue",
}
# Closed OneDev states <-> GitHub closed state_reason.
CLOSED_STATE_TO_GH_REASON = {
    "Closed": "completed",
    "Not Planned": "not_planned",
    "Duplicate Issue": "duplicate",
}
GH_REASON_TO_CLOSED_STATE = {v: k for k, v in CLOSED_STATE_TO_GH_REASON.items()}

MANAGED_ISSUE_LABELS = (
    set(GH_TO_ISSUE_TYPE)
    | set(GH_TO_PRIORITY)
    | set(GH_TO_SEVERITY)
    | set(GH_TO_COMPLEXITY)
    | {BREAKING_CHANGE_LABEL}
)

# Explicit OneDev PR label spec -> GitHub label aliases (others match case-insensitively).
PR_LABEL_ALIASES = {"Feature": "enhancement"}

# Colors/descriptions used when auto-creating managed labels on GitHub.
LABEL_STYLES = {
    "bug": ("d73a4a", "Something isn't working"),
    "documentation": ("0075ca", "Improvements or additions to documentation"),
    "enhancement": ("a2eeef", "New feature or request"),
    "improvement": ("1d76db", "Enhancement to existing behavior or UX"),
    "refactor": ("5319e7", "Code restructuring without behavior changes"),
    "performance": ("fbca04", "Performance or efficiency optimization"),
    "build-failed": ("b60205", "CI/CD or build failure"),
    "security": ("ee0701", "Security vulnerability or hardening"),
    "incident": ("d93f0b", "Production outage or live operational incident"),
    "technical-debt": ("c5def5", "Deferred cleanup or technical debt"),
    "dependencies": ("0366d6", "Dependency upgrade or migration"),
    "infrastructure": ("0e8a16", "Servers, containers, CI/CD, or deployment"),
    "testing": ("bfd4f2", "Unit, integration, or end-to-end tests"),
    "question": ("d876e3", "Support request or question"),
    "research": ("d4c5f9", "Spike, prototype, or feasibility investigation"),
    "compliance": ("006b75", "Licensing, privacy, audit, or policy"),
    "priority:minor": ("c2e0c6", "OneDev priority: Minor"),
    "priority:major": ("f9d0c4", "OneDev priority: Major"),
    "priority:critical": ("b60205", "OneDev priority: Critical"),
    "severity:cosmetic": ("ededed", "OneDev severity: Cosmetic"),
    "severity:major": ("e99695", "OneDev severity: Major"),
    "severity:critical": ("b60205", "OneDev severity: Critical"),
    "complexity:trivial": ("c2e0c6", "OneDev complexity: Trivial"),
    "complexity:small": ("bfdadc", "OneDev complexity: Small"),
    "complexity:large": ("fef2c0", "OneDev complexity: Large"),
    "complexity:epic": ("5319e7", "OneDev complexity: Epic"),
    "breaking-change": ("b60205", "Breaking API or behavior change"),
}

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

# More deletions than this in one run is more likely lost access than real deletes.
MAX_UNLINKS_PER_RUN = 3
PLATFORM_NAMES = {"od": "OneDev", "gh": "GitHub"}


class Missing(SyncError):
    """The item no longer exists on one platform (HTTP 404/410)."""

    def __init__(self, side, message):
        super().__init__(message)
        self.side = side


def other(side):
    return "gh" if side == "od" else "od"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encode_list(items):
    return json.dumps(sorted(set(items)))


def choose(left, right, baseline):
    """Three-way comparison. An unresolved conflict never advances the baseline."""
    if left == right:
        return "equal"
    changed = [digest(left) != baseline["od"], digest(right) != baseline["gh"]]
    return {(True, False): "od", (False, True): "gh", (False, False): "unchanged"}.get(
        tuple(changed), "conflict"
    )


def strip_footer(body, footer):
    body = body or ""
    if footer and not body.endswith(footer):
        raise SyncError(
            "Sync attribution was removed or edited; restore it before continuing"
        )
    return body[: -len(footer)] if footer else body


def onedev_fields_to_labels(fields):
    """Map OneDev issue custom fields to canonical managed GitHub label names."""
    labels = []
    types = fields.get("Type") or []
    if isinstance(types, str):
        types = [types]
    for item in types:
        if item in ISSUE_TYPE_TO_GH:
            labels.append(ISSUE_TYPE_TO_GH[item])
    priority = fields.get("Priority")
    if isinstance(priority, list):
        priority = priority[0] if priority else None
    if priority in PRIORITY_TO_GH:
        labels.append(PRIORITY_TO_GH[priority])
    severity = fields.get("Severity")
    if isinstance(severity, list):
        severity = severity[0] if severity else None
    if severity in SEVERITY_TO_GH:
        labels.append(SEVERITY_TO_GH[severity])
    complexity = fields.get("Complexity")
    if isinstance(complexity, list):
        complexity = complexity[0] if complexity else None
    if complexity in COMPLEXITY_TO_GH:
        labels.append(COMPLEXITY_TO_GH[complexity])
    breaking = fields.get("Breaking Change")
    if isinstance(breaking, list):
        breaking = breaking[0] if breaking else None
    if str(breaking).lower() == "true":
        labels.append(BREAKING_CHANGE_LABEL)
    return sorted(set(labels))


def labels_to_onedev_fields(labels):
    """Map canonical managed GitHub label names to OneDev issue custom fields."""
    norm = sorted({label.lower() for label in labels})
    types = [GH_TO_ISSUE_TYPE[l] for l in norm if l in GH_TO_ISSUE_TYPE]
    priorities = [GH_TO_PRIORITY[l] for l in norm if l in GH_TO_PRIORITY]
    severities = [GH_TO_SEVERITY[l] for l in norm if l in GH_TO_SEVERITY]
    complexities = [GH_TO_COMPLEXITY[l] for l in norm if l in GH_TO_COMPLEXITY]
    if len(priorities) > 1:
        raise SyncError(f"Multiple priority labels set on GitHub: {priorities}")
    if len(severities) > 1:
        raise SyncError(f"Multiple severity labels set on GitHub: {severities}")
    if len(complexities) > 1:
        raise SyncError(f"Multiple complexity labels set on GitHub: {complexities}")
    return {
        "Type": types or ["Task"],
        "Priority": priorities[0] if priorities else DEFAULT_PRIORITY,
        "Severity": severities[0] if severities else DEFAULT_SEVERITY,
        "Complexity": complexities[0] if complexities else DEFAULT_COMPLEXITY,
        "Breaking Change": "true" if BREAKING_CHANGE_LABEL in norm else "false",
    }


def iso_to_epoch_day(value):
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (dt.astimezone(timezone.utc) - EPOCH).days


def epoch_day_to_iso(day):
    if day is None:
        return None
    dt = EPOCH + timedelta(days=int(day))
    return dt.strftime("%Y-%m-%dT23:59:59Z")


class Platforms:
    def __init__(self, od, gh):
        self.api = {"od": od, "gh": gh}
        # Project-scoped tokens cannot access users/me or other private profiles.
        # This account ID was verified with the administrator API during setup.
        login = od.call("GET", "tod/get-login-name", response_text=True)
        if login != ONEDEV_ACTOR["name"]:
            raise SyncError(
                "OneDev token owner changed; verify and update ONEDEV_ACTOR"
            )
        self.users = {"od": dict(ONEDEV_ACTOR), "gh": gh.call("GET", "user")}
        self.repo = "repos/" + GITHUB
        self._label_specs = None
        self._gh_labels = None
        self._od_iterations = None
        self._gh_milestones = None

    def label_specs(self):
        if self._label_specs is None:
            specs = self.api["od"].pages("label-specs")
            self._label_specs = {spec["id"]: spec for spec in specs}
        return self._label_specs

    def pr_label_maps(self):
        """Return (spec_id -> gh_label, gh_label -> spec_id, spec_id -> spec)."""
        specs = self.label_specs()
        id_to_gh = {}
        gh_to_id = {}
        for spec_id, spec in specs.items():
            gh_name = PR_LABEL_ALIASES.get(spec["name"], spec["name"].lower())
            id_to_gh[spec_id] = gh_name
            gh_to_id[gh_name] = spec_id
        return id_to_gh, gh_to_id, specs

    def ensure_gh_labels(self, labels):
        if self._gh_labels is None:
            rows = self.api["gh"].pages(f"{self.repo}/labels", github=True)
            self._gh_labels = {row["name"].lower(): row["name"] for row in rows}
        _, gh_to_id, specs = self.pr_label_maps()
        for label in labels:
            key = label.lower()
            if key in self._gh_labels:
                continue
            color, desc = LABEL_STYLES.get(key, ("0d87e9", "Synced from OneDev"))
            if key in gh_to_id and key not in LABEL_STYLES:
                raw_color = (specs[gh_to_id[key]].get("color") or "#0d87e9").lstrip("#")
                if len(raw_color) == 6:
                    color = raw_color
            self.api["gh"].call(
                "POST",
                f"{self.repo}/labels",
                {"name": label, "color": color, "description": desc},
            )
            self._gh_labels[key] = label

    def prepare(self):
        """Create every managed label on GitHub up front so all are selectable in its UI."""
        self.ensure_gh_labels(list(LABEL_STYLES))

    def od_iterations(self):
        if self._od_iterations is None:
            rows = self.api["od"].call("GET", f"projects/{PROJECT_ID}/iterations") or []
            self._od_iterations = {row["name"]: row for row in rows}
        return self._od_iterations

    def gh_milestones(self):
        if self._gh_milestones is None:
            rows = self.api["gh"].pages(
                f"{self.repo}/milestones", github=True, state="all"
            )
            self._gh_milestones = {row["title"]: row for row in rows}
        return self._gh_milestones

    def ensure_od_iteration(self, name, gh_milestone=None):
        existing = self.od_iterations().get(name)
        if existing is not None:
            return existing["id"]
        payload = {
            "projectId": PROJECT_ID,
            "name": name,
            "description": (gh_milestone or {}).get("description") or None,
            "dueDay": iso_to_epoch_day((gh_milestone or {}).get("due_on")),
            "closed": (gh_milestone or {}).get("state") == "closed",
        }
        iteration_id = self.api["od"].call("POST", "iterations", payload)
        self._od_iterations[name] = {**payload, "id": iteration_id}
        return iteration_id

    def ensure_gh_milestone(self, name, od_iteration=None):
        existing = self.gh_milestones().get(name)
        if existing is not None:
            return existing["number"]
        payload = {
            "title": name,
            "state": "closed" if (od_iteration or {}).get("closed") else "open",
        }
        desc = (od_iteration or {}).get("description")
        if desc:
            payload["description"] = desc
        due_on = epoch_day_to_iso((od_iteration or {}).get("dueDay"))
        if due_on:
            payload["due_on"] = due_on
        created = self.api["gh"].call("POST", f"{self.repo}/milestones", payload)
        self._gh_milestones[name] = created
        return created["number"]

    def inventory(self, kind, side):
        if side == "gh":
            rows = self.api[side].pages(
                f"{self.repo}/{kind}", github=True, state="all"
            )
            if kind == "issues":
                rows = [row for row in rows if "pull_request" not in row]
        else:
            field = "Project" if kind == "issues" else "Target Project"
            rows = self.api[side].pages(kind, query=f'"{field}" is "{PROJECT}"')
        return {self.key(side, row): row for row in rows}

    @staticmethod
    def key(side, row):
        return row["number"] if side == "gh" else row["id"]

    def get(self, kind, side, key):
        prefix = self.repo + "/" if side == "gh" else ""
        try:
            row = self.api[side].call("GET", f"{prefix}{kind}/{key}")
        except ClientError as error:
            if error.status in (404, 410):
                raise Missing(side, str(error)) from None
            raise
        if side == "od":
            if kind == "issues":
                row["_fields"] = self.api["od"].call("GET", f"issues/{key}/fields") or {}
                row["_iterations"] = (
                    self.api["od"].call("GET", f"issues/{key}/iterations") or []
                )
            else:
                row["_labels"] = self.api["od"].call("GET", f"pulls/{key}/labels") or []
                row["_assignments"] = (
                    self.api["od"].call("GET", f"pulls/{key}/assignments") or []
                )
        return row

    @staticmethod
    def url(kind, side, row):
        if side == "gh":
            return row["html_url"]
        return f"{ONEDEV}/{PROJECT}/~{kind}/{row['number']}"

    def author(self, side, row):
        if side == "gh":
            return row["user"]["login"]
        user_id = row.get("submitterId", row.get("userId"))
        if user_id is None:
            raise SyncError("OneDev author ID missing")
        if user_id == self.users["od"]["id"]:
            return self.users["od"]["name"]
        for login, uid in ONEDEV_USER_IDS.items():
            if uid == user_id:
                return login
        return f"OneDev user ID {user_id}"

    def is_bot(self, side, row):
        actor = (
            row.get("user", {}).get("id")
            if side == "gh"
            else row.get("submitterId", row.get("userId"))
        )
        return actor == self.users[side]["id"]

    def same_actor(self, origin, author):
        """Return True if origin's author maps 1-to-1 to the destination's posting account."""
        if origin == "od":
            gh_login = self.users.get("gh", {}).get("login")
            mapped = USER_MAP.get(author)
            return bool(mapped and gh_login and mapped.lower() == gh_login.lower())
        od_name = self.users.get("od", {}).get("name")
        gh_to_od = {v.lower(): k for k, v in USER_MAP.items()}
        mapped = gh_to_od.get((author or "").lower())
        return bool(mapped and od_name and mapped == od_name)

    @staticmethod
    def body(side, row):
        return (row.get("body") if side == "gh" else row.get("description")) or ""

    @staticmethod
    def status(kind, side, row):
        if kind == "issues":
            if side == "od":
                return OD_STATE_CANONICAL.get(row["state"], row["state"])
            status = row.get("status")
            name = status.get("name") if isinstance(status, dict) else None
            if row["state"] == "closed":
                if name in GH_STATUS_TO_STATE and GH_STATUS_TO_STATE[name] in CLOSED_STATE_TO_GH_REASON:
                    return GH_STATUS_TO_STATE[name]
                return GH_REASON_TO_CLOSED_STATE.get(row.get("state_reason"), "Closed")
            mapped = GH_STATUS_TO_STATE.get(name, "Open")
            return "Open" if mapped in CLOSED_STATE_TO_GH_REASON else mapped
        if side == "gh":
            return row["state"]
        return "open" if row["status"] == "OPEN" else "closed"

    @staticmethod
    def merged(side, row):
        return bool(row.get("merged_at")) if side == "gh" else row["status"] == "MERGED"

    @staticmethod
    def target(side, row):
        return row["base"]["ref"] if side == "gh" else row["targetBranch"]

    def managed_labels(self, kind, side, row):
        if kind == "issues":
            if side == "od":
                return onedev_fields_to_labels(row.get("_fields") or {})
            raw = [label["name"].lower() for label in row.get("labels") or []]
            managed = sorted({name for name in raw if name in MANAGED_ISSUE_LABELS})
            # Validate mutually exclusive scoped labels early so errors surface cleanly.
            labels_to_onedev_fields(managed)
            return managed
        id_to_gh, gh_to_id, _ = self.pr_label_maps()
        if side == "od":
            return sorted(
                {
                    id_to_gh[item["specId"]]
                    for item in row.get("_labels") or []
                    if item["specId"] in id_to_gh
                }
            )
        raw = [label["name"].lower() for label in row.get("labels") or []]
        return sorted({name for name in raw if name in gh_to_id})

    @staticmethod
    def milestone_name(side, row):
        if side == "gh":
            ms = row.get("milestone")
            return ms["title"] if ms else ""
        iterations = row.get("_iterations") or []
        if len(iterations) > 1:
            raise SyncError(
                "OneDev issue has multiple iterations; GitHub supports at most one milestone"
            )
        return iterations[0]["name"] if iterations else ""

    @staticmethod
    def mapped_assignees(kind, side, row):
        gh_to_od = {v.lower(): k for k, v in USER_MAP.items()}
        id_to_od = {uid: login for login, uid in ONEDEV_USER_IDS.items()}
        if side == "gh":
            logins = [u["login"].lower() for u in row.get("assignees") or []]
            return sorted({gh_to_od[l] for l in logins if l in gh_to_od})
        if kind == "issues":
            raw = (row.get("_fields") or {}).get("Assignees") or []
            if isinstance(raw, str):
                raw = [raw]
            return sorted({u for u in raw if u in USER_MAP})
        return sorted(
            {
                id_to_od[a["userId"]]
                for a in row.get("_assignments") or []
                if a.get("userId") in id_to_od
            }
        )

    def values(self, pair, side, row):
        kind = pair["kind"]
        result = {
            "title": row["title"],
            "body": strip_footer(self.body(side, row), pair["footers"][side]),
            "state": self.status(kind, side, row),
            "labels": encode_list(self.managed_labels(kind, side, row)),
            "assignees": encode_list(self.mapped_assignees(kind, side, row)),
        }
        if kind == "issues":
            result["milestone"] = self.milestone_name(side, row)
        return result

    def update(self, pair, side, field, value, current_row=None, source_row=None):
        kind, key = pair["kind"], pair[side]
        if field == "body":
            value += pair["footers"][side]
        if side == "gh":
            if field == "labels":
                desired = json.loads(value)
                self.ensure_gh_labels(desired)
                managed = (
                    MANAGED_ISSUE_LABELS
                    if kind == "issues"
                    else set(self.pr_label_maps()[1])
                )
                existing = [
                    l["name"] for l in (current_row or {}).get("labels") or []
                ]
                unmanaged = [l for l in existing if l.lower() not in managed]
                self.api["gh"].call(
                    "PATCH",
                    f"{self.repo}/issues/{key}",
                    {"labels": unmanaged + desired},
                )
            elif field == "milestone":
                if value:
                    od_iter = None
                    if source_row:
                        for item in source_row.get("_iterations") or []:
                            if item["name"] == value:
                                od_iter = item
                                break
                    number = self.ensure_gh_milestone(value, od_iter)
                else:
                    number = None
                self.api["gh"].call(
                    "PATCH", f"{self.repo}/issues/{key}", {"milestone": number}
                )
            elif field == "assignees":
                desired_od = json.loads(value)
                desired_gh = [USER_MAP[u] for u in desired_od if u in USER_MAP]
                mapped_gh_lower = {v.lower() for v in USER_MAP.values()}
                existing = [
                    u["login"] for u in (current_row or {}).get("assignees") or []
                ]
                unmanaged = [u for u in existing if u.lower() not in mapped_gh_lower]
                self.api["gh"].call(
                    "PATCH",
                    f"{self.repo}/issues/{key}",
                    {"assignees": unmanaged + desired_gh},
                )
            elif field == "state" and kind == "issues":
                if value in CLOSED_STATE_TO_GH_REASON:
                    payload = {
                        "state": "closed",
                        "state_reason": CLOSED_STATE_TO_GH_REASON[value],
                    }
                else:
                    payload = {"state": "open", "status": STATE_TO_GH_STATUS[value]}
                self.api["gh"].call("PATCH", f"{self.repo}/issues/{key}", payload)
            else:
                self.api["gh"].call("PATCH", f"{self.repo}/{kind}/{key}", {field: value})
            return

        root = f"{kind}/{key}"
        if field == "state":
            if kind == "issues":
                self.api["od"].call(
                    "POST",
                    root + "/state-transitions",
                    {"state": value, "fields": {}},
                )
            else:
                self.api["od"].call(
                    "POST",
                    root + ("/discard" if value == "closed" else "/reopen"),
                    "State synchronized from GitHub. See the linked pull request.",
                )
        elif field == "labels":
            desired = json.loads(value)
            if kind == "issues":
                od_fields = labels_to_onedev_fields(desired)
                self.api["od"].call("POST", f"issues/{key}/fields", od_fields)
            else:
                _, gh_to_id, _ = self.pr_label_maps()
                desired_ids = {gh_to_id[l] for l in desired if l in gh_to_id}
                existing_rows = (current_row or {}).get("_labels") or []
                existing_ids = {r["specId"]: r["id"] for r in existing_rows}
                for spec_id in desired_ids - set(existing_ids):
                    self.api["od"].call(
                        "POST",
                        "pull-request-labels",
                        {"requestId": key, "specId": spec_id},
                    )
                for spec_id in set(existing_ids) - desired_ids:
                    self.api["od"].call(
                        "DELETE", f"pull-request-labels/{existing_ids[spec_id]}"
                    )
        elif field == "milestone":
            if value:
                gh_ms = (source_row or {}).get("milestone")
                iter_id = self.ensure_od_iteration(value, gh_ms)
                self.api["od"].call("POST", f"issues/{key}/iterations", [iter_id])
            else:
                self.api["od"].call("POST", f"issues/{key}/iterations", [])
        elif field == "assignees":
            desired_od = json.loads(value)
            if kind == "issues":
                existing = ((current_row or {}).get("_fields") or {}).get(
                    "Assignees"
                ) or []
                if isinstance(existing, str):
                    existing = [existing]
                unmanaged = [u for u in existing if u not in USER_MAP]
                self.api["od"].call(
                    "POST",
                    f"issues/{key}/fields",
                    {"Assignees": unmanaged + desired_od},
                )
            else:
                desired_ids = {
                    ONEDEV_USER_IDS[u] for u in desired_od if u in ONEDEV_USER_IDS
                }
                managed_ids = set(ONEDEV_USER_IDS.values())
                existing_ids = {
                    a["userId"]
                    for a in (current_row or {}).get("_assignments") or []
                    if a.get("userId") in managed_ids
                }
                for uid in desired_ids - existing_ids:
                    self.api["od"].call("POST", f"pulls/{key}/assignees/{uid}")
                for uid in existing_ids - desired_ids:
                    self.api["od"].call("DELETE", f"pulls/{key}/assignees/{uid}")
        else:
            self.api["od"].call(
                "POST",
                root + "/" + ("description" if field == "body" else field),
                value,
            )

    def create(self, pair, source, branch=None):
        origin, destination, kind = pair["origin"], other(pair["origin"]), pair["kind"]
        title = source["title"]
        body = self.body(origin, source) + pair["footers"][destination]
        if destination == "gh":
            data = {"title": title, "body": body}
            if kind == "pulls":
                data.update(head=branch, base=self.target(origin, source))
            result = self.api[destination].call("POST", f"{self.repo}/{kind}", data)
            return result["number"]
        data = {"title": title, "description": body}
        if kind == "issues":
            gh_labels = self.managed_labels(kind, origin, source)
            data.update(
                projectId=PROJECT_ID,
                confidential=False,
                fields=labels_to_onedev_fields(gh_labels),
            )
        else:
            data.update(
                targetProjectId=PROJECT_ID,
                sourceProjectId=PROJECT_ID,
                targetBranch=self.target(origin, source),
                sourceBranch=branch,
                mergeStrategy="CREATE_MERGE_COMMIT",
                reviewerIds=[],
                assigneeIds=[],
            )
        return self.api[destination].call("POST", kind, data)

    def comments(self, pair, side):
        key, kind = pair[side], pair["kind"]
        if side == "gh":
            return self.api[side].pages(
                f"{self.repo}/issues/{key}/comments", github=True
            )
        return self.api[side].call("GET", f"{kind}/{key}/comments")

    @staticmethod
    def comment_body(side, row):
        return row.get("body" if side == "gh" else "content") or ""

    def write_comment(self, pair, side, body, key=None):
        if side == "gh":
            path = (
                f"{self.repo}/issues/comments/{key}"
                if key
                else f"{self.repo}/issues/{pair[side]}/comments"
            )
            result = self.api[side].call(
                "PATCH" if key else "POST", path, {"body": body}
            )
            return result["id"]
        kind = "issue" if pair["kind"] == "issues" else "pull-request"
        path = kind + "-comments"
        if key:
            self.api[side].call("POST", f"{path}/{key}", body)
            return key
        return self.api[side].call(
            "POST",
            path,
            {
                "issueId" if kind == "issue" else "requestId": pair[side],
                "userId": self.users[side]["id"],
                "content": body,
                "date": datetime.now(timezone.utc).isoformat(),
            },
        )


def sync_field_names(kind):
    if kind == "issues":
        return ("title", "body", "state", "labels", "milestone", "assignees")
    return ("title", "body", "state", "labels", "assignees")


class Bridge:
    def __init__(self, platforms, git, state, apply):
        self.p, self.git, self.state, self.apply = platforms, git, state, apply
        self.errors = []

    def report(self, message):
        print(message, flush=True)

    def problem(self, message):
        self.errors.append(message)
        self.report("Needs attention: " + message)

    def new_pair(self, kind, origin, source):
        destination = other(origin)
        marker = "<!-- sigvyr-sync:" + uuid.uuid4().hex + " -->"
        author = self.p.author(origin, source)
        if self.p.same_actor(origin, author):
            footer = f"\n\n{marker}"
        else:
            link = self.p.url(kind, origin, source)
            # JSON quoting keeps attribution unambiguous, even for unusual login names.
            footer = (
                f"\n\n---\nSynced from {link}, opened by {json.dumps(author)}.\n{marker}"
            )
        return {
            "kind": kind,
            "origin": origin,
            origin: self.p.key(origin, source),
            destination: None,
            "footers": {origin: "", destination: footer},
            "marker": marker,
            "baseline": {},
            "comments": [],
            "attempted": False,
        }

    def complete_pair(self, pair, inventory):
        origin, destination, kind = pair["origin"], other(pair["origin"]), pair["kind"]
        source = self.p.get(kind, origin, pair[origin])
        if source.get("confidential"):
            raise SyncError("Confidential OneDev issue is excluded")
        matches = [
            row
            for row in inventory[destination].values()
            if self.p.body(destination, row).endswith(pair["footers"][destination])
            and self.p.is_bot(destination, row)
        ]
        if len(matches) > 1:
            raise SyncError("Multiple copies match the pending operation")
        if matches:
            pair[destination] = self.p.key(destination, matches[0])
        elif pair["attempted"]:
            raise SyncError(
                "Earlier create has an unknown outcome; inspect before resetting attempted"
            )
        else:
            branch = None
            if kind == "pulls":
                if self.p.status(kind, origin, source) != "open":
                    raise SyncError(
                        "Cannot create a historical PR after its branch was closed"
                    )
                self.git.converge(self.p.target(origin, source))
                branch = self.git.copy_pr_head(origin, source["number"])
            pair["attempted"] = True
            self.state.save()  # Persist intent before a potentially ambiguous POST.
            try:
                pair[destination] = self.p.create(pair, source, branch)
            except ClientError:
                # Server definitely rejected the request (4xx); safe to retry after fix.
                pair["attempted"] = False
                self.state.save()
                raise
        # If creation succeeded but state persistence failed, recover from attribution.
        destination_row = self.p.get(kind, destination, pair[destination])
        destination_values = self.p.values(pair, destination, destination_row)
        for field in sync_field_names(kind):
            # New objects start with destination defaults; sync_fields propagates
            # origin state, labels, milestones, and assignees immediately after.
            base = destination_values[field]
            pair["baseline"][field] = {s: digest(base) for s in SIDES}
        self.state.save()
        inventory[destination][pair[destination]] = destination_row
        self.report(f"Linked {kind}: OneDev {pair['od']} ↔ GitHub {pair['gh']}")

    def sync_fields(self, pair):
        kind = pair["kind"]
        rows = {s: self.p.get(kind, s, pair[s]) for s in SIDES}
        if rows["od"].get("confidential"):
            raise SyncError(
                "Issue is now confidential; public copy needs manual attention"
            )
        if kind == "pulls":
            targets = {self.p.target(s, rows[s]) for s in SIDES}
            if len(targets) != 1:
                raise SyncError(
                    "PR target branches differ; reconcile them on the platforms"
                )
            if self.apply:
                self.git.converge(next(iter(targets)))
                origin = pair["origin"]
                if self.p.status(kind, origin, rows[origin]) == "open":
                    self.git.copy_pr_head(origin, rows[origin]["number"])
                rows = {s: self.p.get(kind, s, pair[s]) for s in SIDES}
        values = {s: self.p.values(pair, s, rows[s]) for s in SIDES}
        for field in sync_field_names(kind):
            if field not in pair["baseline"]:
                # Upgrade older state entries smoothly from destination's current value.
                dest = other(pair["origin"])
                pair["baseline"][field] = {
                    s: digest(values[dest][field]) for s in SIDES
                }
            elif kind == "issues" and field == "state":
                # Migrate legacy lowercase "open"/"closed" baselines to full OneDev state names.
                for old, new in (
                    ("open", "Open"),
                    ("closed", "Closed"),
                    ("Blocked", "In Progress"),
                ):
                    old_digest = digest(old)
                    if all(pair["baseline"]["state"][s] == old_digest for s in SIDES):
                        pair["baseline"]["state"] = {s: digest(new) for s in SIDES}
                        break
            result = choose(
                values["od"][field], values["gh"][field], pair["baseline"][field]
            )
            if result == "conflict":
                self.problem(
                    f"{kind} {pair['od']}/{pair['gh']}: concurrent {field} edits"
                )
                continue
            if result in SIDES:
                destination = other(result)
                if (
                    field == "state"
                    and kind == "pulls"
                    and self.p.merged(destination, rows[destination])
                ):
                    self.problem(
                        f"PR {pair['od']}/{pair['gh']}: merged PR cannot be reopened"
                    )
                    continue
                self.report(
                    f"{kind} {pair['od']}/{pair['gh']}: {field} {result} → {destination}"
                )
                if not self.apply:
                    continue
                self.state.check_deadline()
                # Re-read immediately before writing. API writes lack cross-platform transactions.
                current = self.p.get(kind, destination, pair[destination])
                if (
                    self.p.values(pair, destination, current)[field]
                    != values[destination][field]
                ):
                    raise SyncError("Destination changed during sync; retry next run")
                self.p.update(
                    pair,
                    destination,
                    field,
                    values[result][field],
                    current_row=current,
                    source_row=rows[result],
                )
                values[destination][field] = values[result][field]
            if result != "unchanged" and self.apply:
                baseline = {s: digest(values[s][field]) for s in SIDES}
                if baseline != pair["baseline"][field]:
                    pair["baseline"][field] = baseline
                    self.state.save()

    def sync_comments(self, pair):
        rows = {s: {r["id"]: r for r in self.p.comments(pair, s)} for s in SIDES}
        for mapping in pair["comments"]:
            origin, destination = mapping["origin"], other(mapping["origin"])
            source = rows[origin].get(mapping[origin])
            if source is None:
                # Never delete discussion history on the other platform.
                continue
            body = self.p.comment_body(origin, source)
            if mapping[destination] is None:
                matches = [
                    r
                    for r in rows[destination].values()
                    if self.p.comment_body(destination, r).endswith(mapping["footer"])
                    and self.p.is_bot(destination, r)
                ]
                if len(matches) != 1:
                    self.problem(
                        "Pending comment has an unknown outcome; inspect before retrying"
                    )
                    continue
                mapping[destination] = matches[0]["id"]
                self.state.save()
            copy = rows[destination].get(mapping[destination])
            if copy is None:
                continue  # Do not recreate deliberately removed copies.
            if digest(body) == mapping["baseline"]:
                continue
            copied = strip_footer(
                self.p.comment_body(destination, copy), mapping["footer"]
            )
            if digest(copied) != mapping["baseline"]:
                self.problem(
                    "Both original and mirrored comment were edited; reconcile manually"
                )
                continue
            self.report(f"Comment edit {origin} → {destination}")
            if self.apply:
                self.state.check_deadline()
                self.p.write_comment(
                    pair, destination, body + mapping["footer"], mapping[destination]
                )
                mapping["baseline"] = digest(body)
                self.state.save()
        known = {
            s: {m[s] for m in pair["comments"] if m[s] is not None} for s in SIDES
        }
        for origin in SIDES:
            destination = other(origin)
            for key, row in rows[origin].items():
                if key in known[origin]:
                    continue
                self.report(f"New comment {origin} → {destination}")
                if not self.apply:
                    continue
                self.state.check_deadline()
                author = self.p.author(origin, row)
                marker = "<!-- sigvyr-comment:" + uuid.uuid4().hex + " -->"
                if self.p.same_actor(origin, author):
                    footer = f"\n\n{marker}"
                else:
                    footer = f"\n\n---\nComment by {json.dumps(author)} on {origin}, ID {key}.\n{marker}"
                body = self.p.comment_body(origin, row)
                mapping = {
                    "origin": origin,
                    origin: key,
                    destination: None,
                    "footer": footer,
                    "baseline": digest(body),
                }
                pair["comments"].append(mapping)
                self.state.save()
                mapping[destination] = self.p.write_comment(
                    pair, destination, body + footer
                )
                self.state.save()
                known[destination].add(mapping[destination])

    def closed(self, kind, side, row):
        status = self.p.status(kind, side, row)
        if kind == "issues":
            return status in CLOSED_STATE_TO_GH_REASON
        return status == "closed"

    def unlink(self, pair, gone, inventory):
        """Close the surviving copy of an item deleted on the other platform."""
        kind = pair["kind"]
        if pair[gone] in inventory[gone]:
            # Listed but not fetchable: likely permissions, not a deletion.
            raise SyncError(f"{PLATFORM_NAMES[gone]} copy is listed but cannot be read")
        self.unlinks += 1
        if self.unlinks > MAX_UNLINKS_PER_RUN:
            raise SyncError(
                f"More than {MAX_UNLINKS_PER_RUN} deletions in one run; "
                "check token access before unlinking"
            )
        survivor = other(gone)
        noun = "issue" if kind == "issues" else "pull request"
        self.report(
            f"{kind} {pair['od']}/{pair['gh']}: deleted on {PLATFORM_NAMES[gone]}, "
            f"unlinking {PLATFORM_NAMES[survivor]} copy"
        )
        if not self.apply:
            return
        try:
            row = self.p.get(kind, survivor, pair[survivor])
        except Missing:
            row = None  # Deleted on both sides; nothing left to close.
        if row is not None:
            self.p.write_comment(
                pair,
                survivor,
                f"The linked {PLATFORM_NAMES[gone]} {noun} was deleted, so this "
                f"{noun} is no longer synced and has been closed.",
            )
            if not self.closed(kind, survivor, row):
                value = "Not Planned" if kind == "issues" else "closed"
                self.p.update(pair, survivor, "state", value, row, None)
        pair["unlinked"] = gone
        self.state.save()

    def run(self):
        self.unlinks = 0
        if self.apply:
            try:
                self.p.prepare()
            except SyncError as error:
                self.problem(f"Could not create managed GitHub labels: {error}")
        for kind in ("issues", "pulls"):
            inventory = {s: self.p.inventory(kind, s) for s in SIDES}
            pairs = [p for p in self.state.data["pairs"] if p["kind"] == kind]
            for pair in pairs:
                if pair.get("unlinked"):
                    continue
                if any(pair[s] is None for s in SIDES):
                    if self.apply:
                        try:
                            self.complete_pair(pair, inventory)
                        except SyncError as error:
                            self.problem(str(error))
            known = {s: {p[s] for p in pairs if p[s] is not None} for s in SIDES}
            # Snapshot inventory before creating copies so they cannot loop back.
            for origin in SIDES:
                for key, source in list(inventory[origin].items()):
                    if key in known[origin] or source.get("confidential"):
                        continue
                    if kind == "pulls" and self.p.status(kind, origin, source) != "open":
                        continue  # Only new/open PRs can be recreated faithfully.
                    self.report(f"New {kind} from {origin}, ID {key}")
                    if not self.apply:
                        continue
                    pair = self.new_pair(kind, origin, source)
                    self.state.data["pairs"].append(pair)
                    pairs.append(pair)
                    self.state.save()
                    try:
                        self.complete_pair(pair, inventory)
                        known[other(origin)].add(pair[other(origin)])
                    except SyncError as error:
                        self.problem(str(error))
            for pair in pairs:
                if pair.get("unlinked") or any(pair[s] is None for s in SIDES):
                    continue
                try:
                    try:
                        self.sync_fields(pair)
                        self.sync_comments(pair)
                    except Missing as gone:
                        self.unlink(pair, gone.side, inventory)
                except SyncError as error:
                    self.problem(f"{kind} {pair['od']}/{pair['gh']}: {error}")
        return not self.errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Write changes to both platforms"
    )
    args = parser.parse_args()
    state = None
    try:
        tokens = {"od": os.environ["ONEDEV_TOKEN"], "gh": os.environ["GITHUB_TOKEN"]}
        platforms = Platforms(
            API(ONEDEV + "/~api", tokens["od"]),
            API("https://api.github.com", tokens["gh"]),
        )
        git = Git(
            {
                "od": ONEDEV + "/" + PROJECT + ".git",
                "gh": "https://github.com/" + GITHUB + ".git",
            },
            tokens,
        )
        state = State(git, args.apply)
        state.acquire()
        result = Bridge(platforms, git, state, args.apply).run()
        print("Sync completed" if args.apply else "Read-only preflight completed")
        return 0 if result else 1
    except (SyncError, KeyError) as error:
        print(f"Sync stopped: {error}", file=sys.stderr)
        return 1
    finally:
        if state is not None:
            state.release()


if __name__ == "__main__":
    sys.exit(main())
