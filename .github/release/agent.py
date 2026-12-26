"""根据 Git 历史准备可审查的发版 PR。所有入口默认只读。"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONFIG = json.loads((HERE / "project.json").read_text(encoding="utf-8"))
LOG = "CHANGELOG.md"
TITLE = "# 发布日志\n\n"
SEMVER = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
ENTRY = re.compile(r"## v(" + SEMVER + r")\n\n<!-- base: ([0-9a-f]{40}) -->\n\n")
GROUPS = ("重要变更", "新增", "修复", "改进", "维护")
PLACEHOLDER = "请改写为对用户可见的变化"
RED_FLAGS = re.compile(
    r"(?i)(?:[a-z]:[/\\]|/(?:home|Users)/|[\x00-\x1f\x7f]|<|>|\uFFFD|"
    r"(?:gh[pousr]_|github_pat_|sk-)[a-z0-9_-]{12,}|[a-z]+://\S+:\S+@|"
    r"(?:token|password|secret|api[_-]?key)\s*[:=]\s*\S+|"
    r"\b(?:10|127|192\.168)\.\d+\.\d+(?:\.\d+)?\b)"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args):
    cmd = ["git", "--no-optional-locks", "-c", "core.quotepath=false", *args]
    return subprocess.check_output(cmd, cwd=ROOT).decode("utf-8").rstrip("\n")


def read_at(ref, name):
    require(re.fullmatch("[0-9a-f]{40}", ref), "必须使用完整提交 SHA")
    return git("show", f"{ref}:{name}") + "\n" if git("ls-tree", ref, "--", name) else ""


def header(content):
    if not content:
        return None
    match = ENTRY.match(content.removeprefix(TITLE))
    require(content.startswith(TITLE) and match, "发布日志头或基线格式错误")
    return match.groups()


def version_key(value):
    require(re.fullmatch(SEMVER, value), "版本格式应为 X.Y.Z")
    return tuple(map(int, value.split(".")))


def next_version(previous, bump):
    if not previous:
        version_key(CONFIG["initial"])
        return CONFIG["initial"]
    major, minor, patch = version_key(previous)
    return {"major": f"{major+1}.0.0", "minor": f"{major}.{minor+1}.0",
            "patch": f"{major}.{minor}.{patch+1}"}[bump]


def classify(subject, body):
    action = subject.partition(":")[0]
    if action.endswith("!") or re.search(r"(?m)^BREAKING[ -]CHANGE:", body):
        return "重要变更"
    if re.match(r"^(feat(?:\(|:)|新增|添加|支持|实现)", subject, re.I):
        return "新增"
    if re.match(r"^(fix(?:\(|:)|修复|修正|解决)", subject, re.I):
        return "修复"
    if re.match(r"^(docs|test|chore|build|ci)(\(|:)", subject):
        return "维护"
    return "改进"


def safe_line(line):
    require(isinstance(line, str) and line.strip() == line and 0 < len(line) <= 220,
            "每条发布说明需要 1 至 220 个字符")
    require(not RED_FLAGS.search(line), "说明含本机路径、敏感信息或无效字符，请先脱敏")
    require(not re.search(r"[@\[\]]|\$\{\{", line), "说明中请避免账号提及、链接和表达式")
    return line


def latest_tag(head):
    tags = [t[1:] for t in git("tag", "--merged", head, "--list", "v*").splitlines()
            if re.fullmatch("v" + SEMVER, t)]
    return max(tags, key=version_key, default=None)


def changes_since(previous, head):
    """提案与最终审核都从同一段 Git 历史判定破坏性变更。"""
    items = []
    if previous:
        changes = git("log", "--no-merges", "--reverse", "--format=%H%x00%s%x00%b%x00",
                      f"v{previous}..{head}").strip("\n")
        fields = changes.split("\0")
        for i in range(0, len(fields) - 1, 3):
            sha, line, body = (part.strip() for part in fields[i:i + 3])
            category = classify(line, body)
            try:
                safe_line(line)
            except ValueError:
                line = PLACEHOLDER
            items.append({"commit": sha, "group": category, "text": line})
    else:
        items = [{"commit": head, "group": "新增", "text": CONFIG["summary"]}]
    require(items, "当前提交已经发布，尚无新变更")
    return items


def plan(bump="auto"):
    head = git("rev-parse", "HEAD")
    require(git("rev-parse", "--is-shallow-repository") == "false", "需要完整提交历史与版本标签")
    old = header(read_at(head, LOG))
    previous = latest_tag(head)
    require((old[0] if old else None) == previous, "发布日志与标签不一致，请先取回标签或完成上次发布")
    items = changes_since(previous, head)
    if bump == "auto":
        groups = {row["group"] for row in items}
        bump = "major" if "重要变更" in groups else "minor" if "新增" in groups else "patch"
    return {"repository": CONFIG["repository"], "base": head, "previous": previous,
            "bump": bump, "version": next_version(previous, bump), "changes": items}


def validate_note(text, group, breaking, major):
    require(safe_line(text) != PLACEHOLDER, "请完成发布说明改写")
    if breaking:
        require(group == "重要变更" and major, "破坏性变更应保留重要变更分组并升级主版本")


def validate_proposal(doc):
    require(isinstance(doc, dict) and doc.get("bump") in ("major", "minor", "patch"), "缺少有效版本级别")
    current = plan(doc["bump"])
    require(doc.keys() == current.keys() and all(doc[k] == current[k] for k in current if k != "changes"),
            "仓库、提交基线或版本已变化，请重新生成计划")
    changes = doc["changes"]
    require(isinstance(changes, list) and len(changes) == len(current["changes"]), "提交清单不完整")
    for row, original in zip(changes, current["changes"]):
        require(isinstance(row, dict) and row.keys() == original.keys()
                and row["commit"] == original["commit"] and row["group"] in GROUPS, "变更来源或分组不正确")
        validate_note(row["text"], row["group"], original["group"] == "重要变更", doc["bump"] == "major")
    return current


def render(doc):
    result = []
    for group in GROUPS:
        rows = [row for row in doc["changes"] if row["group"] == group]
        if not rows:
            continue
        result.append("### " + group)
        summary = {}
        for row in rows:
            summary.setdefault(row["text"], []).append(row["commit"][:10])
        result.append("\n".join(f"- {line}（{', '.join(ids)}）" for line, ids in summary.items()))
    return "\n\n".join(result) + "\n"


def native_versions(ref, version):
    """只改交付物真正读取的版本。套件版本独立于各应用自身版本。"""
    values = {}
    for name in CONFIG.get("native", []):
        t = read_at(ref, name)
        require(t, "版本文件缺失 " + name)
        if name in ("package.json", "package-lock.json"):
            obj = json.loads(t)
            old = obj["version"]
            require(version_key(old) <= version_key(version), f"{name} 版本倒退")
            if name == "package-lock.json":
                require(obj["packages"][""]["version"] == old, "锁文件根版本与包版本不匹配")
            count = 2 if name == "package-lock.json" else 1
            # 锁中其他依赖也可能同版，只替换最前面的包和根工作区。
            pattern = r'(?m)^(\s*"version":\s*")' + re.escape(old) + r'(".*)$'
            t, n = re.subn(pattern, lambda m: m[1] + version + m[2], t, count=count)
            require(n == count, "无法定位包版本")
            verify = json.loads(t)
            obj["version"] = version
            if count == 2:
                obj["packages"][""]["version"] = version
            require(obj == verify, "包版本之外发生变化")
        else:
            key = "version" if name == "pyproject.toml" else "__version__"
            pattern = rf'(?m)^({key} = ")({SEMVER})("$)'
            match = re.search(pattern, t)
            require(match and version_key(match[2]) <= version_key(version), "未识别或倒退的 Python 版本")
            t, n = re.subn(pattern, lambda m: m[1] + version + m[3], t)
            require(n == 1, "版本字段不唯一")
        values[name] = t
    return values


def prepare(doc):
    validate_proposal(doc)
    require(not git("status", "--porcelain", "--untracked-files=normal"), "请先处理已有本地更改")
    head, version = doc["base"], doc["version"]
    require(not git("tag", "-l", "v" + version), "标签已经存在")
    old = read_at(head, LOG)
    files = native_versions(head, version)
    files[LOG] = (TITLE + f"## v{version}\n\n<!-- base: {head} -->\n\n" +
                  render(doc) + ("\n" + old.removeprefix(TITLE) if old else ""))
    paths = []
    for name, content in files.items():
        p = ROOT / name
        require(p.resolve() == p and (not p.exists() or p.is_file()), "目标路径异常")
        if p.exists():
            require(bool(read_at(head, name)) and p.read_text(encoding="utf8").rstrip("\n") ==
                    read_at(head, name).rstrip("\n"), "目标已变更或未纳管 " + name)
        if content == read_at(head, name):
            continue
        paths.append((p, content))
    require(git("rev-parse", "HEAD") == head, "HEAD 已变化")
    backups = []
    try:
        for p, content in paths:
            old_bytes = p.read_bytes() if p.exists() else None
            if old_bytes is not None:
                backups.append((p, old_bytes))
            with p.open("w" if old_bytes is not None else "x", encoding="utf8", newline="\n") as out:
                out.write(content)
    except OSError:
        for p, backup in backups:
            p.write_bytes(backup)
        raise
    return {"branch": "release/v" + version, "base": head, "version": version,
            "files": [p.relative_to(ROOT).as_posix() for p, _ in paths]}


def release_record(head):
    log = read_at(head, LOG)
    parsed = header(log)
    require(parsed, "没有发版记录")
    version, source = parsed
    base_log = read_at(source, LOG)
    prior = header(base_log)
    previous = prior[0] if prior else None
    require(latest_tag(source) == previous, "发版基线缺少前一版本标签")
    require(version in {next_version(previous, b) for b in ("major", "minor", "patch")},
            "版本号没有按规则递增")
    require(git("rev-parse", head + "^1") == source, "发版分支已过时，需基于最新默认分支重新准备")
    old_content = base_log.removeprefix(TITLE)
    require(not old_content or log.endswith("\n" + old_content), "历史发布日志被改写")
    body = ENTRY.sub("", log.removeprefix(TITLE), count=1)
    body = body.removesuffix("\n" + old_content) if old_content else body
    require(re.fullmatch(r"(?:### [^\n]+\n\n(?:- [^\n]+\n)+\n?)+", body), "发布说明格式错误")
    history = changes_since(previous, source)
    expected = [item["commit"][:10] for item in history]
    breaking = {item["commit"][:10] for item in history if item["group"] == "重要变更"}
    major = version == next_version(previous, "major")
    listed = []
    group = None
    for line in body.splitlines():
        if line.startswith("### "):
            group = line[4:]
            require(group in GROUPS, "未知发布分组")
        elif line:
            match = re.fullmatch(r"- (.+)（([0-9a-f]{10}(?:, [0-9a-f]{10})*)）", line)
            require(match, "发布说明缺少来源提交")
            ids = match[2].split(", ")
            validate_note(match[1], group, not breaking.isdisjoint(ids), major)
            listed.extend(ids)
    require(sorted(listed) == sorted(expected), "发布说明遗漏或重复引用了源提交")
    native = native_versions(source, version)
    changed = set(git("diff", "--name-only", "-z", source, head).rstrip("\0").split("\0"))
    require(LOG in changed and changed <= {LOG, *native}, "发版 PR 只能更新日志和版本文件")
    for f, t in native.items():
        require(read_at(head, f) == t, "应用版本不一致 " + f)
    return {"tag": "v" + version, "version": version, "base": source, "head": head,
            "body": body.rstrip(), "repository": CONFIG["repository"]}


def pull_request(apply=False):
    record = release_record(git("rev-parse", "HEAD"))
    name = "release/" + record["tag"]
    require(git("branch", "--show-current") == name, f"请在 {name} 分支操作")
    require(not git("status", "--porcelain", "--untracked-files=normal"), "请先处理工作树改动")
    repo = record["repository"]
    base = CONFIG["branch"]
    subject = f"release: {record['tag']}"
    intent = {"repository": repo, "base": base, "branch": name, "title": subject,
              "head": record["head"], "notes": record["body"]}
    if not apply:
        return intent
    # 只提交已推送的审核请求。版本标签和 Release 由合并后的独立工作流写入。
    for ref, expected in ((base, record["base"]), (name, record["head"])):
        remote = subprocess.check_output(
            ["gh", "api", f"repos/{repo}/git/ref/heads/{ref}", "--jq", ".object.sha"],
            cwd=ROOT, text=True).strip()
        require(remote == expected, "远端分支与本地计划不一致 " + ref)
    current = json.loads(subprocess.check_output(
        ["gh", "pr", "list", "--repo", repo, "--head", name, "--base", base,
         "--state", "open", "--json", "url,headRefOid"], cwd=ROOT))
    if current:
        require(len(current) == 1 and current[0]["headRefOid"] == record["head"], "同名 PR 指向其他提交")
        intent["url"] = current[0]["url"]
    else:
        description = (record["body"] + "\n\n审核版本 " + record["head"] +
                       "\n\n请核对版本、变更及制品范围，审核操作见 RELEASING.md。")
        result = subprocess.run(["gh", "pr", "create", "--repo", repo, "--base", base,
                                 "--head", name, "--title", subject, "--body-file", "-"],
                                input=description.encode(), capture_output=True, check=True, cwd=ROOT)
        intent["url"] = result.stdout.decode().strip()
    return intent


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    template = commands.add_parser("plan")
    template.add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto")
    template.add_argument("--output", type=Path)
    change = commands.add_parser("prepare")
    change.add_argument("proposal", type=Path)
    commands.add_parser("record")
    pr = commands.add_parser("pr", help="显示发版 PR 预览")
    pr.add_argument("--open", action="store_true", help="使用已授权的 GitHub CLI 创建或回读已推送分支的 PR")
    args = cli.parse_args()
    if args.action == "plan":
        data = plan(args.bump)
    elif args.action == "prepare":
        data = prepare(json.loads(args.proposal.read_text(encoding="utf-8-sig")))
    elif args.action == "pr":
        data = pull_request(args.open)
    else:
        data = release_record(git("rev-parse", "HEAD"))
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    if getattr(args, "output", None):
        with args.output.open("x", encoding="utf8", newline="\n") as f:
            f.write(payload + "\n")
    else:
        print(payload)


if __name__ == "__main__":
    main()
