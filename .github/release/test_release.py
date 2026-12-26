"""离线回归。Git 历史仅在临时仓库中生成，远端写入使用内存替身。"""
import subprocess
from unittest.mock import Mock
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import assets
import publish


class History(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="release-fixture-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        test_cfg = {"repository": "owner/demo", "branch": "main", "initial": "0.2.0", "summary": "首次交付"}
        for attr, value in [("CONFIG", test_cfg), ("ROOT", self.root)]:
            scope = patch.object(agent, attr, value)
            scope.start()
            self.addCleanup(scope.stop)
        self.run_git("init", "-q", "-b", "main")
        self.run_git("config", "user.name", "Local Fixture")
        self.run_git("config", "user.email", "fixture@example.invalid")
        self.run_git("config", "commit.gpgsign", "false")
        self.run_git("config", "tag.gpgsign", "false")
        self.run_git("config", "core.hooksPath", str(self.root / ".git/empty-hooks"))
        self.commit("init")

    def run_git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def commit(self, subject):
        self.run_git("add", "--", ".")
        self.run_git("commit", "-q", "--allow-empty", "-m", subject)

    def first(self):
        doc = agent.plan()
        agent.prepare(doc)
        self.commit("release: v0.2.0")
        self.assertEqual(agent.release_record(agent.git("rev-parse", "HEAD"))["tag"], "v0.2.0")
        self.run_git("tag", "v0.2.0")

    def test_first_and_followup(self):
        self.first()
        with self.assertRaises(ValueError):
            agent.plan()
        self.commit("fix: 补充诊断")
        self.assertEqual(agent.plan()["version"], "0.2.1")
        self.commit("feat: 支持导出")
        doc = agent.plan()
        self.assertEqual(doc["version"], "0.3.0")
        doc["changes"][0]["text"] = "显示错误原因"
        agent.prepare(doc)
        self.commit("release: v0.3.0")
        record = agent.release_record(agent.git("rev-parse", "HEAD"))
        self.assertIn("显示错误原因", record["body"])
        self.assertNotIn("首次交付", record["body"])

    def test_dirty_and_stale(self):
        doc = agent.plan()
        self.commit("feat: 新变更")
        with self.assertRaises(ValueError):
            agent.prepare(doc)
        doc = agent.plan()
        (self.root / "draft").write_text("draft", encoding="utf8")
        with self.assertRaises(ValueError):
            agent.prepare(doc)

    def test_breaking_and_notes(self):
        self.first()
        self.commit("feat(api)!: 更换参数")
        self.assertEqual(agent.plan()["version"], "1.0.0")
        for invalid in ["a\nb", "token=example", "C:/Users/test", "@all", "<script>"]:
            doc = agent.plan()
            doc["changes"][0]["text"] = invalid
            with self.assertRaises(ValueError):
                agent.prepare(doc)
        altered = agent.plan()
        altered["changes"][0]["commit"] = "a" * 40
        with self.assertRaises(ValueError):
            agent.prepare(altered)
        with self.assertRaises(ValueError):
            agent.prepare(agent.plan("minor"))

    def test_record_accepts_grouped_breaking_changes(self):
        self.first()
        self.commit("feat(api)!: 调整参数")
        self.commit("fix: 更换入口\n\nBREAKING CHANGE: 旧入口已移除")
        doc = agent.plan()
        for item in doc["changes"]:
            item["text"] = "迁移调用入口和参数"
        agent.prepare(doc)
        self.commit("release: v1.0.0")
        record = agent.release_record(agent.git("rev-parse", "HEAD"))
        self.assertEqual(record["version"], "1.0.0")
        self.assertEqual(record["body"].count("迁移调用入口和参数"), 1)
        for item in doc["changes"]:
            self.assertIn(item["commit"][:10], record["body"])

    def test_record_rejects_downgraded_breaking_version(self):
        self.first()
        self.commit("feat(api)!: 更换参数")
        agent.prepare(agent.plan())
        log = self.root / agent.LOG
        text = log.read_text(encoding="utf8").replace("## v1.0.0", "## v0.3.0", 1)
        log.write_text(text, encoding="utf8")
        self.commit("release: edited version")
        with self.assertRaisesRegex(ValueError, "破坏性变更"):
            agent.release_record(agent.git("rev-parse", "HEAD"))

    def test_record_rejects_reclassified_breaking_change(self):
        self.first()
        self.commit("fix: 更换参数\n\nBREAKING CHANGE: 参数不兼容")
        agent.prepare(agent.plan())
        log = self.root / agent.LOG
        text = log.read_text(encoding="utf8").replace("### 重要变更", "### 修复", 1)
        log.write_text(text, encoding="utf8")
        self.commit("release: edited notes")
        with self.assertRaisesRegex(ValueError, "破坏性变更"):
            agent.release_record(agent.git("rev-parse", "HEAD"))

    def test_record_rejects_placeholder_after_prepare(self):
        agent.prepare(agent.plan())
        log = self.root / agent.LOG
        text = log.read_text(encoding="utf8").replace("首次交付", "请改写为对用户可见的变化", 1)
        log.write_text(text, encoding="utf8")
        self.commit("release: placeholder")
        with self.assertRaisesRegex(ValueError, "发布说明"):
            agent.release_record(agent.git("rev-parse", "HEAD"))

    def test_no_other_edits_in_release(self):
        agent.prepare(agent.plan())
        (self.root / "unexpected.py").write_text("pass", encoding="utf8")
        self.commit("release")
        with self.assertRaises(ValueError):
            agent.release_record(agent.git("rev-parse", "HEAD"))

    def test_wrong_repository(self):
        p = agent.plan()
        p["repository"] = "other/repo"
        with self.assertRaises(ValueError):
            agent.prepare(p)

    def test_pr_preview_and_release_history(self):
        doc = agent.plan()
        self.run_git("switch", "-c", "release/v0.2.0")
        agent.prepare(doc)
        self.commit("release: v0.2.0")
        with patch.object(agent.subprocess, "run", wraps=subprocess.run) as calls:
            intent = agent.pull_request()
            self.assertEqual(intent["branch"], "release/v0.2.0")
            self.assertTrue(all(call.args[0][0] == "git" for call in calls.call_args_list))

    def test_unattributed_notes_are_blocked(self):
        doc = agent.plan()
        agent.prepare(doc)
        path = self.root / agent.LOG
        text = path.read_text(encoding="utf8")
        path.write_text(text.replace("（" + doc["base"][:10] + "）", "（0000000000）"), encoding="utf8")
        self.commit("release: tampered")
        with self.assertRaises(ValueError):
            agent.release_record(agent.git("rev-parse", "HEAD"))


class MemoryGitHub:
    def __init__(self):
        self.ref = None
        self.release = None
        self.files = []
        self.writes = []
        self.fail_upload = False

    def pages(self, path):
        if path.startswith("/releases?"):
            return [self.release] if self.release else []
        if path.startswith("/releases/5/assets?"):
            return self.files
        raise AssertionError(path)

    def api(self, path, method="GET", data=None, optional=False):
        if method == "GET":
            if path.startswith("/git/ref/tags/"):
                return self.ref
            if path == "/releases/5":
                return self.release
        self.writes.append((method, path))
        if (method, path) == ("POST", "/releases"):
            self.release = dict(data, id=5, html_url="offline")
            return self.release
        if (method, path) == ("POST", "/git/refs"):
            self.ref = {"ref": data["ref"], "object": {"sha": data["sha"], "type": "commit"}}
            return self.ref
        if (method, path) == ("PATCH", "/releases/5"):
            self.release.update(data)
            return self.release
        raise AssertionError((method, path))

    def upload(self, tag, path):
        if self.fail_upload and self.files:
            raise RuntimeError("interrupted")
        self.writes.append(("upload", path.name))
        self.files.append({"name": path.name, "state": "uploaded", "digest": "sha256:" + assets.sha(path)})


class Delivery(unittest.TestCase):
    def setUp(self):
        self.client = MemoryGitHub()
        temp = tempfile.TemporaryDirectory(prefix="delivery-")
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name).resolve()
        self.record = {"repository": agent.CONFIG["repository"], "head": "f" * 40,
                       "tag": "v1.2.3", "version": "1.2.3", "body": "修复展示"}
        scope = patch.dict(assets.CONFIG, assets=["demo-{version}.zip"])
        scope.start()
        self.addCleanup(scope.stop)
        source = Path(__file__).resolve()
        self.payload = self.out / "demo-1.2.3.zip"
        assets.archive(self.payload, {"source.py": source})
        assets.seal(self.out, "1.2.3", self.record["head"])

    def deliver(self):
        return publish.publish(self.client, self.record, self.out, 1)

    def test_reject_workspace_aliases(self):
        for name in ("docs/file.lnk", "demo.URL", "nested/demo.website", "start.pif"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                assets.check_name(name)
        alias = self.out / "alias"
        alias.hardlink_to(self.payload)
        with self.assertRaises(ValueError):
            assets.check_file(self.payload)

    def test_idempotent(self):
        first = self.deliver()
        count = len(self.client.writes)
        self.assertEqual(first, self.deliver())
        self.assertEqual(count, len(self.client.writes))
        self.assertFalse(self.client.release["draft"])

    def test_resume_partial(self):
        self.client.fail_upload = True
        with self.assertRaises(RuntimeError):
            self.deliver()
        self.assertTrue(self.client.release["draft"])
        self.assertIsNone(self.client.ref)
        self.client.fail_upload = False
        self.deliver()
        self.assertEqual(len(self.client.files), 3)

    def test_no_overwrite_conflict(self):
        self.client.ref = {"ref": "refs/tags/v1.2.3", "object": {"sha": "a" * 40, "type": "commit"}}
        with self.assertRaises(ValueError):
            self.deliver()
        self.assertEqual([], self.client.writes)

    def test_corrupt_local_or_remote(self):
        self.deliver()
        self.client.files[0]["digest"] = "different"
        with self.assertRaises(ValueError):
            self.deliver()
        with self.payload.open("ab") as stream:
            stream.write(b"drift")
        with self.assertRaises(ValueError):
            self.deliver()

    def test_unexpected_file(self):
        (self.out / ".env").write_bytes(b"not-a-real-secret")
        with self.assertRaises(ValueError):
            self.deliver()
        for name in ["../x", "foo/../../x", ".env", "a/private/file", "private.key", "D:/test", "a\\b"]:
            with self.assertRaises(ValueError):
                assets.check_name(name)


class Approval(unittest.TestCase):
    def setUp(self):
        self.repo = agent.CONFIG["repository"]
        self.client = Mock()
        self.record = {"repository": self.repo, "head": "a" * 40, "tag": "v1.0.0"}
        self.pr = {"number": 1, "merge_commit_sha": self.record["head"], "merged_at": "2026-01-02T00:00:00Z",
                   "base": {"repo": {"full_name": self.repo}, "ref": agent.CONFIG["branch"]},
                   "head": {"repo": {"full_name": self.repo}, "ref": "release/v1.0.0", "sha": "b" * 40}}
        self.review = {"user": {"login": "reviewer", "type": "User"}, "state": "APPROVED",
                       "author_association": "COLLABORATOR", "commit_id": self.pr["head"]["sha"],
                       "submitted_at": "2026-01-01T00:00:00Z"}
        self.client.api.return_value = {"full_name": self.repo, "private": agent.CONFIG["private"], "tree": {"sha": "d" * 40},
                                        "default_branch": agent.CONFIG["branch"], "owner": {"login": "owner"}}

    def test_approval_bound_to_tip(self):
        self.client.pages.side_effect = [[self.pr], [self.review]]
        self.assertEqual(publish.reviewed_pr(self.client, self.record), 1)
        self.client.pages.side_effect = [[self.pr], [dict(self.review, commit_id="9" * 40)], []]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)

    def test_owner_can_record_approval_of_personal_pr(self):
        comment = {"user": {"login": "owner", "type": "User"},
                   "body": "/release-approved " + self.pr["head"]["sha"], "updated_at": self.review["submitted_at"]}
        self.client.pages.side_effect = [[self.pr], [], [comment]]
        self.assertEqual(publish.reviewed_pr(self.client, self.record), 1)
        self.client.pages.side_effect = [[self.pr], [], [dict(comment, updated_at="2027-01-01T00:00:00Z")]]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)

    def test_direct_push_and_fork_rejected(self):
        self.client.pages.side_effect = [[]]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)
        self.pr["head"]["repo"]["full_name"] = "other/repo"
        self.client.pages.side_effect = [[self.pr]]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)

    def test_merge_with_extra_edits(self):
        self.client.api.side_effect = [self.client.api.return_value, {"tree": {"sha": "a" * 40}},
                                       {"tree": {"sha": "d" * 40}}]
        self.client.pages.side_effect = [[self.pr], [self.review]]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)

    def test_visibility_and_changes_requested(self):
        self.client.pages.side_effect = [[self.pr], [dict(self.review, state="CHANGES_REQUESTED")]]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)
        self.client.api.return_value["private"] = not agent.CONFIG["private"]
        with self.assertRaises(ValueError):
            publish.reviewed_pr(self.client, self.record)


if __name__ == "__main__":
    unittest.main()
