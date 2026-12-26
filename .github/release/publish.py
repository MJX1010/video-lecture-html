"""从已审核、已合并的发版 PR 创建 GitHub Release。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from agent import CONFIG, ROOT, git, release_record, require
from assets import SUMS, verify


class GitHub:
    def __init__(self, repo):
        self.repo = repo

    def run(self, args, data=None, optional=False):
        result = subprocess.run(["gh", *args], cwd=ROOT, capture_output=True,
                                input=json.dumps(data).encode() if data is not None else None,
                                timeout=600)
        if result.returncode:
            if optional and b"HTTP 404" in result.stderr:
                return None
            raise RuntimeError(f"GitHub CLI 操作失败 {args[0]}，请检查权限、网络和 Actions 日志")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def api(self, path, method="GET", data=None, optional=False):
        args = ["api", f"repos/{self.repo}{path}", "--method", method]
        if data is not None:
            args.extend(["--input", "-"])
        return self.run(args, data, optional)

    def pages(self, path):
        pages = self.run(["api", f"repos/{self.repo}{path}", "--paginate", "--slurp"])
        return [item for page in pages for item in page]

    def upload(self, tag, file):
        subprocess.run(["gh", "release", "upload", tag, str(file), "--repo", self.repo],
                       check=True, timeout=1200, cwd=ROOT)


def reviewed_pr(client, record):
    """以合并提交、来源仓和最终 PR 头为准，拒绝过期批准和未审的直接推送。"""
    repo, head = record["repository"], record["head"]
    remote = client.api("")
    require(remote["full_name"] == repo and remote["private"] == CONFIG["private"]
            and remote["default_branch"] == CONFIG["branch"], "仓库身份、可见性或默认分支改变")
    candidates = client.pages(f"/commits/{head}/pulls?per_page=100")
    matches = [pr for pr in candidates if pr.get("merged_at") and pr.get("merge_commit_sha") == head
               and pr["base"]["ref"] == CONFIG["branch"]
               and pr["base"]["repo"]["full_name"] == repo
               and pr["head"]["ref"] == "release/" + record["tag"]
               and (pr["head"].get("repo") or {}).get("full_name") == repo]
    require(len(matches) == 1, "未找到对应版本已合并的本仓发版 PR")
    pr = matches[0]
    number, tip = pr["number"], pr["head"]["sha"]
    reviewed_tree = client.api(f"/git/commits/{tip}")["tree"]["sha"]
    merged_tree = client.api(f"/git/commits/{head}")["tree"]["sha"]
    require(reviewed_tree == merged_tree, "合并树与被审核的 PR 内容不一致")
    reviews = client.pages(f"/pulls/{number}/reviews?per_page=100")
    latest = {}
    for review in reviews:
        if review.get("state") in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest[review["user"]["login"]] = review
    trusted = [v for v in latest.values()
               if v.get("author_association") in {"OWNER", "MEMBER", "COLLABORATOR"}
               and v["user"].get("type") == "User"]
    require(not any(r["state"] == "CHANGES_REQUESTED" for r in trusted), "存在未解决的修改请求")
    approved = any(r["state"] == "APPROVED" and r["commit_id"] == tip
                   and r["submitted_at"] <= pr["merged_at"] for r in trusted)
    if not approved:
        # 个人仓库的 PR 作者不能在 GitHub 批准自己的 PR。仓库所有者可以在合并前签认精确提交。
        owner = remote["owner"]["login"]
        comments = client.pages(f"/issues/{number}/comments?per_page=100")
        approved = any((c.get("user") or {}).get("login") == owner
                       and c["user"].get("type") == "User"
                       and c["body"].strip() == f"/release-approved {tip}"
                       and c["updated_at"] <= pr["merged_at"] for c in comments)
    require(approved, "合并前缺少针对最终 PR 提交的人工批准")
    return number


def tag_head(client, tag):
    ref = client.api(f"/git/ref/tags/{tag}", optional=True)
    if not ref:
        return None
    require(ref["ref"] == "refs/tags/" + tag and ref["object"]["type"] == "commit", "标签类型冲突")
    return ref["object"]["sha"]


def match_assets(items, checks, complete):
    names = set()
    for item in items:
        name = item["name"]
        require(name in checks and name not in names and item["state"] == "uploaded"
                and item.get("digest") == "sha256:" + checks[name],
                "远端资产与预期不一致，请保留原草稿并核查 " + name)
        names.add(name)
    if complete:
        require(names == set(checks), "远端资产不完整")
    return names


def publish(client, record, out, number):
    tag, head = record["tag"], record["head"]
    checks = verify(out, record["version"], head)
    identity = f"<!-- release: {record['repository']} {head} {checks[SUMS]} -->"
    body = f"{record['body']}\n\n发版审核 #{number} · 提交 {head}\n\n{identity}"
    name = CONFIG["title"] + " " + tag
    existing = tag_head(client, tag)
    require(existing in (None, head), "该标签已指向其他提交")
    all_releases = client.pages("/releases?per_page=100")
    found = [r for r in all_releases if r["tag_name"] == tag]
    require(len(found) <= 1, "发现同标签的多个发布记录")
    if found:
        release = found[0]
        require(release["body"].replace("\r\n", "\n").rstrip() == body
                and release["name"] == name and not release["prerelease"]
                and release["target_commitish"] == head, "同名版本的说明、目标或资产批次不同")
    else:
        require(existing is None, "已存在独立标签，拒绝接管")
        release = client.api("/releases", "POST", {
            "tag_name": tag, "target_commitish": head, "draft": True, "prerelease": False,
            "name": name, "body": body,
        })
    path = f"/releases/{release['id']}"
    uploaded = match_assets(client.pages(path + "/assets?per_page=100"), checks, not release["draft"])
    if release["draft"]:
        for filename in sorted(set(checks) - uploaded):
            client.upload(tag, out / filename)
        match_assets(client.pages(path + "/assets?per_page=100"), checks, True)
        if tag_head(client, tag) is None:
            client.api("/git/refs", "POST", {"ref": "refs/tags/" + tag, "sha": head})
        require(tag_head(client, tag) == head, "创建标签后回读不一致")
        client.api(path, "PATCH", {"draft": False})
    final = client.api(path)
    require(not final["draft"] and final["tag_name"] == tag and tag_head(client, tag) == head,
            "发布状态或标签回读不一致")
    match_assets(client.pages(path + "/assets?per_page=100"), checks, True)
    return {"release": final["html_url"], "head": head, "tag": tag, "assets": sorted(checks)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="省略时仅验证审核记录")
    args = parser.parse_args()
    repo, branch = CONFIG["repository"], CONFIG["branch"]
    head = git("rev-parse", "HEAD")
    require(os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_EVENT_NAME") in ("push", "workflow_dispatch")
            and os.environ.get("GITHUB_REPOSITORY") == repo
            and os.environ.get("GITHUB_REF") == "refs/heads/" + branch
            and os.environ.get("GITHUB_SHA") == head, "仅允许默认分支上的受信任发布任务")
    record = release_record(head)
    client = GitHub(repo)
    number = reviewed_pr(client, record)
    print(json.dumps(publish(client, record, args.out.absolute(), number) if args.out
                     else {"reviewed": number, "head": head, "tag": record["tag"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
