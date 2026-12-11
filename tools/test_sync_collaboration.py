import copy
import json
import unittest

from sync_collaboration import (
    CLOSED_STATE_TO_GH_REASON,
    STATE_TO_GH_STATUS,
    MANAGED_ISSUE_LABELS,
    ONEDEV_USER_IDS,
    USER_MAP,
    MAX_UNLINKS_PER_RUN,
    Bridge,
    Missing,
    Platforms,
    choose,
    digest,
    labels_to_onedev_fields,
    onedev_fields_to_labels,
    other,
    strip_footer,
)
from sync_transport import ClientError, SyncError


class MemoryState:
    def __init__(self):
        self.data = {"pairs": []}

    def save(self):
        pass

    def check_deadline(self):
        pass


class MemoryGit:
    def __init__(self):
        self.branches = []

    def converge(self, branch):
        self.branches.append(branch)

    def copy_pr_head(self, origin, number):
        return f"sync/{origin}/{number}"


class MemoryPlatforms(Platforms):
    def __init__(self):
        self.rows = {
            kind: {side: {} for side in ("od", "gh")} for kind in ("issues", "pulls")
        }
        self.discussions = {"od": {}, "gh": {}}
        self.writes = []
        self.fail_create_after_write = False
        self.prepared = 0
        self._label_specs = {
            1: {"id": 1, "name": "Bug", "color": "#d73a4a"},
            2: {"id": 2, "name": "Documentation", "color": "#0075ca"},
            3: {"id": 3, "name": "Feature", "color": "#a2eeef"},
            4: {"id": 4, "name": "Refactor", "color": "#5319e7"},
        }
        self.gh_repo_labels = {"bug", "documentation", "enhancement"}
        self.od_iters = {}
        self.gh_ms = {}
        self.users = {
            "od": {"id": 14, "name": "github"},
            "gh": {"id": 100, "login": "Ozy-Viking"},
        }

    def label_specs(self):
        return self._label_specs

    def seed(self, side, kind="issues", **changes):
        key = len(self.rows[kind][side]) + 1
        row = {
            "id": key,
            "number": key,
            "title": "Example",
            "description": "Text",
            "body": "Text",
            "state": "Open" if side == "od" else "open",
            "status": "OPEN",
            "html_url": f"https://github.com/example/{key}",
            "bot": False,
            "confidential": False,
            "targetBranch": "main",
            "base": {"ref": "main"},
            "labels": [],
            "assignees": [],
            "milestone": None,
            "_fields": {
                "Type": ["Task"],
                "Priority": "Normal",
                "Severity": "Minor",
                "Complexity": "Medium",
                "Breaking Change": "false",
                "Assignees": [],
            },
            "_iterations": [],
            "_labels": [],
            "_assignments": [],
        }
        row.update(changes)
        self.rows[kind][side][key] = row
        return row

    def inventory(self, kind, side):
        return copy.deepcopy(self.rows[kind][side])

    def get(self, kind, side, key):
        if key not in self.rows[kind][side]:
            raise Missing(side, f"{kind}/{key}: HTTP 404")
        return copy.deepcopy(self.rows[kind][side][key])

    def author(self, side, row):
        return row.get("author", "author")

    def is_bot(self, side, row):
        return row.get("bot", False)

    def create(self, pair, source, branch=None):
        origin = pair["origin"]
        destination = other(origin)
        body = self.body(origin, source) + pair["footers"][destination]
        extra = {}
        if destination == "od" and pair["kind"] == "issues":
            gh_labels = self.managed_labels("issues", origin, source)
            extra["_fields"] = {
                **labels_to_onedev_fields(gh_labels),
                "Assignees": [],
            }
        row = self.seed(
            destination,
            pair["kind"],
            title=source["title"],
            body=body,
            description=body,
            bot=True,
            **extra,
        )
        self.writes.append(("create", destination))
        if self.fail_create_after_write:
            self.fail_create_after_write = False
            raise SyncError("Simulated timeout after server accepted create")
        return self.key(destination, row)

    def update(self, pair, side, field, value, current_row=None, source_row=None):
        kind = pair["kind"]
        row = self.rows[kind][side][pair[side]]
        if field == "body":
            row["body" if side == "gh" else "description"] = (
                value + pair["footers"][side]
            )
        elif field == "state":
            if kind == "issues":
                if side == "gh":
                    closed = value in CLOSED_STATE_TO_GH_REASON
                    row["state"] = "closed" if closed else "open"
                    row["state_reason"] = CLOSED_STATE_TO_GH_REASON.get(value)
                    row["status"] = {
                        "name": {
                            "Closed": "Done",
                            "Not Planned": "Not planned",
                            "Duplicate Issue": "Duplicate",
                        }[value]
                        if closed
                        else STATE_TO_GH_STATUS[value]
                    }
                else:
                    row["state"] = value
            else:
                row["state"] = value if side == "gh" else value.title()
                row["status"] = "OPEN" if value == "open" else "DISCARDED"
        elif field == "labels":
            desired = json.loads(value)
            if side == "gh":
                managed = (
                    MANAGED_ISSUE_LABELS
                    if kind == "issues"
                    else set(self.pr_label_maps()[1])
                )
                unmanaged = [
                    l["name"]
                    for l in row["labels"]
                    if l["name"].lower() not in managed
                ]
                for lbl in desired:
                    self.gh_repo_labels.add(lbl.lower())
                row["labels"] = [{"name": n} for n in unmanaged + desired]
            elif kind == "issues":
                row["_fields"].update(labels_to_onedev_fields(desired))
            else:
                _, gh_to_id, _ = self.pr_label_maps()
                row["_labels"] = [
                    {"id": i + 1, "requestId": row["id"], "specId": gh_to_id[l]}
                    for i, l in enumerate(desired)
                    if l in gh_to_id
                ]
        elif field == "milestone":
            if side == "gh":
                if value:
                    self.gh_ms.setdefault(value, {"number": len(self.gh_ms) + 1, "title": value})
                    row["milestone"] = self.gh_ms[value]
                else:
                    row["milestone"] = None
            else:
                if value:
                    self.od_iters.setdefault(
                        value, {"id": len(self.od_iters) + 1, "name": value}
                    )
                    row["_iterations"] = [self.od_iters[value]]
                else:
                    row["_iterations"] = []
        elif field == "assignees":
            desired_od = json.loads(value)
            if side == "gh":
                mapped_gh = {v.lower() for v in USER_MAP.values()}
                unmanaged = [
                    u["login"]
                    for u in row["assignees"]
                    if u["login"].lower() not in mapped_gh
                ]
                row["assignees"] = [
                    {"login": l}
                    for l in unmanaged + [USER_MAP[u] for u in desired_od]
                ]
            elif kind == "issues":
                unmanaged = [
                    u for u in row["_fields"]["Assignees"] if u not in USER_MAP
                ]
                row["_fields"]["Assignees"] = unmanaged + desired_od
            else:
                managed_ids = set(ONEDEV_USER_IDS.values())
                unmanaged = [
                    a
                    for a in row["_assignments"]
                    if a.get("userId") not in managed_ids
                ]
                row["_assignments"] = unmanaged + [
                    {"requestId": row["id"], "userId": ONEDEV_USER_IDS[u]}
                    for u in desired_od
                ]
        else:
            row[field] = value
        self.writes.append(("update", side, field))

    def prepare(self):
        self.prepared += 1

    def comments(self, pair, side):
        return copy.deepcopy(list(self.discussions[side].values()))

    def write_comment(self, pair, side, body, key=None):
        key = key or len(self.discussions[side]) + 1
        self.discussions[side][key] = {
            "id": key,
            "body": body,
            "content": body,
            "bot": True,
        }
        self.writes.append(("comment", side))
        return key


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.p, self.git, self.state = MemoryPlatforms(), MemoryGit(), MemoryState()
        self.bridge = Bridge(self.p, self.git, self.state, True)
        self.bridge.report = lambda message: None

    def run_sync(self, apply=True):
        bridge = Bridge(self.p, self.git, self.state, apply)
        bridge.report = lambda message: None
        return bridge.run()

    def test_issues_created_both_directions_without_feedback(self):
        self.p.seed("od", title="OneDev issue")
        self.p.seed("gh", title="GitHub issue")
        self.assertTrue(self.run_sync())
        self.assertEqual(len(self.state.data["pairs"]), 2)
        self.assertEqual(len(self.p.rows["issues"]["od"]), 2)
        self.assertEqual(len(self.p.rows["issues"]["gh"]), 2)
        writes = list(self.p.writes)
        self.assertTrue(self.run_sync())
        self.assertEqual(writes, self.p.writes)

    def test_managed_labels_prepared_only_when_applying(self):
        self.run_sync(apply=False)
        self.assertEqual(self.p.prepared, 0)
        self.run_sync()
        self.assertEqual(self.p.prepared, 1)

    def test_destination_edits_flow_back_to_original(self):
        self.p.seed("od")
        self.run_sync()
        self.p.rows["issues"]["gh"][1]["title"] = "Edited on GitHub"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["title"], "Edited on GitHub")

    def test_conflict_does_not_advance_baseline_or_overwrite(self):
        self.p.seed("od")
        self.run_sync()
        baseline = copy.deepcopy(self.state.data["pairs"][0]["baseline"]["title"])
        self.p.rows["issues"]["gh"][1]["title"] = "GitHub edit"
        self.p.rows["issues"]["od"][1]["title"] = "OneDev edit"
        self.assertFalse(self.run_sync())
        self.assertEqual(baseline, self.state.data["pairs"][0]["baseline"]["title"])
        self.assertEqual(self.p.rows["issues"]["gh"][1]["title"], "GitHub edit")
        self.p.rows["issues"]["od"][1]["title"] = "GitHub edit"
        self.assertTrue(self.run_sync())

    def test_create_timeout_recovers_without_duplicate(self):
        self.p.seed("gh")
        self.p.fail_create_after_write = True
        self.assertFalse(self.run_sync())
        self.assertTrue(self.run_sync())
        self.assertEqual(len(self.p.rows["issues"]["od"]), 1)
        self.assertEqual(len(self.state.data["pairs"]), 1)

    def test_missing_pending_create_is_not_blindly_retried(self):
        source = self.p.seed("gh")
        pair = self.bridge.new_pair("issues", "gh", source)
        pair["attempted"] = True
        self.state.data["pairs"].append(pair)
        self.assertFalse(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"], {})

    def test_client_error_resets_attempted_flag(self):
        self.p.seed("gh")
        orig_create = self.p.create

        def reject(pair, source, branch=None):
            raise ClientError("POST issues: HTTP 406 (rejected)")

        self.p.create = reject
        self.assertFalse(self.run_sync())
        self.assertFalse(self.state.data["pairs"][0]["attempted"])
        self.p.create = orig_create
        self.assertTrue(self.run_sync())
        self.assertEqual(len(self.p.rows["issues"]["od"]), 1)

    def test_comment_copy_does_not_loop_and_edits_propagate(self):
        self.p.seed("od")
        self.p.discussions["od"][1] = {"id": 1, "content": "Hello", "bot": False}
        self.run_sync()
        count = len(self.p.writes)
        self.assertTrue(self.run_sync())
        self.assertEqual(len(self.p.writes), count)
        self.p.discussions["od"][1]["content"] = "Updated"
        self.run_sync()
        self.assertTrue(self.p.discussions["gh"][1]["body"].startswith("Updated"))

    def test_confidential_issue_never_exports(self):
        self.p.seed("od", confidential=True)
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.writes, [])

    def test_issue_made_confidential_stops_all_further_sync(self):
        self.p.seed("od")
        self.run_sync()
        self.p.rows["issues"]["od"][1]["confidential"] = True
        self.p.rows["issues"]["od"][1]["description"] = "Now private"
        self.p.discussions["od"][1] = {"id": 1, "content": "Private"}
        writes = list(self.p.writes)
        self.assertFalse(self.run_sync())
        self.assertEqual(self.p.writes, writes)

    def test_read_only_does_not_create_objects_or_state(self):
        self.p.seed("od")
        self.p.seed("gh", kind="pulls")
        self.assertTrue(self.run_sync(apply=False))
        self.assertEqual(self.p.writes, [])
        self.assertEqual(self.state.data["pairs"], [])
        self.assertEqual(self.git.branches, [])

    def test_closure_and_reopening_both_ways(self):
        self.p.seed("od", state="Closed")
        self.run_sync()
        self.assertEqual(self.p.rows["issues"]["gh"][1]["state"], "closed")
        self.p.rows["issues"]["gh"][1]["state"] = "open"
        self.run_sync()
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "Open")

    def gh_status(self):
        return (self.p.rows["issues"]["gh"][1].get("status") or {}).get("name")

    def test_onedev_state_syncs_via_github_native_status(self):
        self.p.seed("od", state="In Progress")
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["gh"][1]["state"], "open")
        self.assertEqual(self.gh_status(), "In progress")
        # Unrelated GitHub edits leave state alone on both sides.
        self.p.rows["issues"]["gh"][1]["title"] = "Updated"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "In Progress")
        # Changing GitHub status updates OneDev state.
        self.p.rows["issues"]["gh"][1]["status"] = {"name": "In review"}
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "In Review")
        # Backlog and Todo both mean OneDev Open.
        self.p.rows["issues"]["gh"][1]["status"] = {"name": "Backlog"}
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "Open")
        # Closing on OneDev closes on GitHub.
        self.p.rows["issues"]["od"][1]["state"] = "Closed"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["gh"][1]["state"], "closed")

    def test_closed_variants_sync_both_ways(self):
        self.p.seed("od", state="Open")
        self.assertTrue(self.run_sync())
        gh = self.p.rows["issues"]["gh"][1]
        od = self.p.rows["issues"]["od"][1]
        od["state"] = "Not Planned"
        self.assertTrue(self.run_sync())
        self.assertEqual((gh["state"], gh["state_reason"]), ("closed", "not_planned"))
        od["state"] = "Duplicate Issue"
        self.assertTrue(self.run_sync())
        self.assertEqual(gh["state_reason"], "duplicate")
        # GitHub close as Done (status) -> OneDev Closed.
        gh["status"] = {"name": "Done"}
        gh["state_reason"] = "completed"
        self.assertTrue(self.run_sync())
        self.assertEqual(od["state"], "Closed")
        # Without a status, state_reason decides.
        gh["status"] = None
        gh["state_reason"] = "not_planned"
        self.assertTrue(self.run_sync())
        self.assertEqual(od["state"], "Not Planned")
        # Reopen on GitHub.
        gh["state"], gh["status"], gh["state_reason"] = "open", {"name": "Todo"}, None
        self.assertTrue(self.run_sync())
        self.assertEqual(od["state"], "Open")

    def test_deleted_issue_closes_and_unlinks_survivor(self):
        self.p.seed("od", state="In Progress")
        self.assertTrue(self.run_sync())
        del self.p.rows["issues"]["gh"][1]
        self.assertTrue(self.run_sync())
        od = self.p.rows["issues"]["od"][1]
        self.assertEqual(od["state"], "Not Planned")
        self.assertIn("deleted", list(self.p.discussions["od"].values())[-1]["body"])
        self.assertEqual(self.state.data["pairs"][0]["unlinked"], "gh")
        # Later runs neither recreate the deleted copy nor touch the survivor.
        writes = list(self.p.writes)
        od["title"] = "Edited after unlink"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.writes, writes)
        self.assertEqual(self.p.rows["issues"]["gh"], {})

    def test_deleted_on_onedev_closes_github_copy(self):
        self.p.seed("gh")
        self.assertTrue(self.run_sync())
        del self.p.rows["issues"]["od"][1]
        self.assertTrue(self.run_sync())
        gh = self.p.rows["issues"]["gh"][1]
        self.assertEqual((gh["state"], gh["state_reason"]), ("closed", "not_planned"))

    def test_already_closed_survivor_keeps_its_state(self):
        self.p.seed("od", state="Closed")
        self.assertTrue(self.run_sync())
        del self.p.rows["issues"]["gh"][1]
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "Closed")

    def test_unreadable_but_listed_item_is_not_treated_as_deleted(self):
        self.p.seed("od")
        self.assertTrue(self.run_sync())
        original_get = self.p.get

        def flaky_get(kind, side, key):
            if side == "gh":
                raise Missing("gh", "HTTP 404")
            return original_get(kind, side, key)

        self.p.get = flaky_get
        self.assertFalse(self.run_sync())
        self.assertNotIn("unlinked", self.state.data["pairs"][0])
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "Open")

    def test_mass_deletion_stops_after_limit(self):
        count = MAX_UNLINKS_PER_RUN + 2
        for _ in range(count):
            self.p.seed("od")
        self.assertTrue(self.run_sync())
        self.p.rows["issues"]["gh"].clear()
        self.assertFalse(self.run_sync())
        unlinked = [p for p in self.state.data["pairs"] if p.get("unlinked")]
        self.assertEqual(len(unlinked), MAX_UNLINKS_PER_RUN)

    def test_blocked_is_in_progress_on_github_without_ping_pong(self):
        self.p.seed("od", state="In Progress")
        self.assertTrue(self.run_sync())
        writes = list(self.p.writes)
        # Blocked <-> In Progress on OneDev is invisible to GitHub.
        self.p.rows["issues"]["od"][1]["state"] = "Blocked"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.writes, writes)
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "Blocked")
        # A seeded Blocked issue shows as In progress on GitHub.
        self.p.seed("od", state="Blocked")
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["gh"][2]["status"]["name"], "In progress")

    def test_legacy_state_baselines_migrate_without_conflict(self):
        self.p.seed("od", state="Open")
        self.assertTrue(self.run_sync())
        # Simulate legacy state.json baseline storing digest("open").
        self.state.data["pairs"][0]["baseline"]["state"] = {
            "od": digest("open"),
            "gh": digest("open"),
        }
        self.p.rows["issues"]["od"][1]["state"] = "In Progress"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.gh_status(), "In progress")
        # Baselines recorded as "Blocked" by the label-based version migrate too.
        self.state.data["pairs"][0]["baseline"]["state"] = {
            "od": digest("Blocked"),
            "gh": digest("Blocked"),
        }
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["state"], "In Progress")

    def test_issue_fields_and_github_labels_sync_bidirectionally(self):
        self.p.seed(
            "od",
            _fields={
                "Type": ["Bug", "Security"],
                "Priority": "Critical",
                "Severity": "Major",
                "Complexity": "Small",
                "Breaking Change": "true",
                "Assignees": [],
            },
        )
        self.assertTrue(self.run_sync())
        gh_labels = sorted(
            l["name"] for l in self.p.rows["issues"]["gh"][1]["labels"]
        )
        self.assertEqual(
            gh_labels,
            [
                "breaking-change",
                "bug",
                "complexity:small",
                "priority:critical",
                "security",
                "severity:major",
            ],
        )
        # Preserve unmanaged GitHub labels while updating managed ones back to OneDev.
        self.p.rows["issues"]["gh"][1]["labels"] = [
            {"name": "good first issue"},
            {"name": "enhancement"},
            {"name": "priority:major"},
        ]
        self.assertTrue(self.run_sync())
        od_fields = self.p.rows["issues"]["od"][1]["_fields"]
        self.assertEqual(od_fields["Type"], ["New Feature"])
        self.assertEqual(od_fields["Priority"], "Major")
        self.assertEqual(od_fields["Severity"], "Minor")
        self.assertEqual(od_fields["Complexity"], "Medium")
        self.assertEqual(od_fields["Breaking Change"], "false")
        # Next run is a no-op and preserves "good first issue".
        writes = list(self.p.writes)
        self.assertTrue(self.run_sync())
        self.assertEqual(writes, self.p.writes)
        self.assertIn(
            "good first issue",
            [l["name"] for l in self.p.rows["issues"]["gh"][1]["labels"]],
        )

    def test_pr_labels_sync_bidirectionally_and_preserve_unmanaged(self):
        self.p.seed(
            "gh",
            kind="pulls",
            labels=[{"name": "enhancement"}, {"name": "good first issue"}],
        )
        self.assertTrue(self.run_sync())
        self.assertEqual(
            [l["specId"] for l in self.p.rows["pulls"]["od"][1]["_labels"]], [3]
        )
        # Add Bug label in OneDev -> propagates to GitHub while keeping "good first issue".
        self.p.rows["pulls"]["od"][1]["_labels"].append(
            {"id": 2, "requestId": 1, "specId": 1}
        )
        self.assertTrue(self.run_sync())
        gh_names = sorted(
            l["name"] for l in self.p.rows["pulls"]["gh"][1]["labels"]
        )
        self.assertEqual(gh_names, ["bug", "enhancement", "good first issue"])

    def test_milestones_and_iterations_sync_bidirectionally(self):
        self.p.seed("od", _iterations=[{"id": 1, "name": "v0.1.0"}])
        self.assertTrue(self.run_sync())
        self.assertEqual(
            self.p.rows["issues"]["gh"][1]["milestone"]["title"], "v0.1.0"
        )
        self.p.rows["issues"]["gh"][1]["milestone"] = {"number": 2, "title": "v0.2.0"}
        self.assertTrue(self.run_sync())
        self.assertEqual(
            [i["name"] for i in self.p.rows["issues"]["od"][1]["_iterations"]],
            ["v0.2.0"],
        )
        self.p.rows["issues"]["gh"][1]["milestone"] = None
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["issues"]["od"][1]["_iterations"], [])

    def test_assignees_sync_bidirectionally_and_preserve_unmapped(self):
        self.p.seed(
            "od",
            _fields={
                "Type": ["Task"],
                "Priority": "Normal",
                "Severity": "Minor",
                "Complexity": "Medium",
                "Breaking Change": "false",
                "Assignees": ["ozy-viking", "other-od-user"],
            },
        )
        self.assertTrue(self.run_sync())
        self.assertEqual(
            [u["login"] for u in self.p.rows["issues"]["gh"][1]["assignees"]],
            ["Ozy-Viking"],
        )
        self.p.rows["issues"]["gh"][1]["assignees"] = [{"login": "external-user"}]
        self.assertTrue(self.run_sync())
        self.assertEqual(
            self.p.rows["issues"]["od"][1]["_fields"]["Assignees"],
            ["other-od-user"],
        )

    def test_multiple_priority_labels_on_github_reports_error(self):
        self.p.seed(
            "gh",
            labels=[{"name": "priority:major"}, {"name": "priority:critical"}],
        )
        self.assertFalse(self.run_sync())

    def test_field_label_roundtrip_is_bijective(self):
        samples = [
            [],
            ["bug"],
            ["bug", "documentation", "priority:critical", "severity:major", "complexity:epic", "breaking-change"],
            ["enhancement", "priority:minor", "severity:cosmetic", "complexity:trivial"],
        ]
        for labels in samples:
            fields = labels_to_onedev_fields(labels)
            self.assertEqual(onedev_fields_to_labels(fields), sorted(labels))

    def test_pr_creation_and_closure_do_not_merge(self):
        self.p.seed("gh", kind="pulls")
        self.assertTrue(self.run_sync())
        self.p.rows["pulls"]["gh"][1]["state"] = "closed"
        self.p.rows["pulls"]["gh"][1]["merged_at"] = "2026-09-11"
        self.assertTrue(self.run_sync())
        self.assertEqual(self.p.rows["pulls"]["od"][1]["status"], "DISCARDED")

    def test_attribution_removal_is_visible(self):
        with self.assertRaises(SyncError):
            strip_footer("edited", "\nfooter")

    def test_equal_concurrent_edits_converge(self):
        baseline = {side: digest("old") for side in ("od", "gh")}
        self.assertEqual(choose("same", "same", baseline), "equal")

    def test_project_scoped_token_does_not_need_private_user_profiles(self):
        class ScopedAPI:
            def call(self, method, path, **kwargs):
                if path == "tod/get-login-name":
                    return "github"
                if path == "user":
                    return {"id": 100, "login": "Ozy-Viking"}
                raise AssertionError(f"Unexpected private account lookup: {path}")

        platforms = Platforms(ScopedAPI(), ScopedAPI())
        self.assertEqual(platforms.author("od", {"userId": 1}), "ozy-viking")
        self.assertEqual(platforms.author("od", {"userId": 2}), "OneDev user ID 2")
        self.assertTrue(platforms.is_bot("od", {"submitterId": 14}))
        self.assertFalse(platforms.is_bot("od", {"submitterId": 1}))
        self.assertTrue(platforms.same_actor("od", "ozy-viking"))
        self.assertFalse(platforms.same_actor("od", "OneDev user ID 2"))
        self.assertFalse(platforms.same_actor("gh", "Ozy-Viking"))

    def test_mapped_actor_omits_visible_footer_but_keeps_invisible_marker(self):
        self.p.seed("od", author="ozy-viking", description="Clean body")
        self.p.discussions["od"][1] = {
            "id": 1,
            "content": "Clean comment",
            "author": "ozy-viking",
            "bot": False,
        }
        self.assertTrue(self.run_sync())
        gh_issue_body = self.p.rows["issues"]["gh"][1]["body"]
        self.assertNotIn("Synced from", gh_issue_body)
        self.assertIn("<!-- sigvyr-sync:", gh_issue_body)
        gh_comment_body = self.p.discussions["gh"][1]["body"]
        self.assertNotIn("Comment by", gh_comment_body)
        self.assertIn("<!-- sigvyr-comment:", gh_comment_body)
        # External / non-matching actor still gets visible attribution.
        self.p.discussions["gh"][2] = {
            "id": 2,
            "body": "External comment",
            "author": "someone-else",
            "bot": False,
        }
        self.assertTrue(self.run_sync())
        od_comment_body = self.p.discussions["od"][2]["content"]
        self.assertIn('Comment by "someone-else" on gh', od_comment_body)


if __name__ == "__main__":
    unittest.main()
