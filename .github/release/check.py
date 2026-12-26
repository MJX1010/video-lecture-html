"""自动检查 PR 和构建契约。此入口没有远程写操作。"""
import json
import os
from pathlib import Path

from agent import CONFIG, HERE, LOG, git, header, read_at, release_record, require
from assets import expected


def check():
    require(CONFIG["repository"] == os.environ.get("GITHUB_REPOSITORY", CONFIG["repository"]), "仓库名不符")
    require(CONFIG["branch"] in ("main", "master"), "默认分支配置不可用")
    require(CONFIG["runner"] in {"windows-2022", "ubuntu-24.04"}, "未知执行环境")
    expected(CONFIG["initial"])
    for path in HERE.glob("*.py"):
        compile(path.read_bytes(), str(path), "exec")
    event = os.getenv("GITHUB_EVENT_NAME", "")
    head = git("rev-parse", "HEAD")
    changelog = read_at(head, LOG)
    current = header(changelog)
    result = {"repository": CONFIG["repository"], "version": current[0] if current else CONFIG["initial"],
              "commit": head, "event": event, "release": False}
    if event == "pull_request":
        pr = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())["pull_request"]
        changed = changelog != read_at(pr["base"]["sha"], LOG)
        if changed or pr["head"]["ref"].startswith("release/"):
            record = release_record(head)
            require(pr["head"]["ref"] == "release/" + record["tag"], "发版分支名应与日志一致")
            require(pr["head"]["repo"]["full_name"] == CONFIG["repository"], "发版分支须在本仓")
            require(record["base"] == pr["base"]["sha"], "PR 基线已经过时")
            result["release"] = True
    elif event == "push" or os.getenv("RELEASE_MODE") == "resume":
        record = release_record(head)
        if event == "push":
            payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
            require(payload["before"] == record["base"], "推送基线与审核内容不一致")
        result["release"] = True
    return result


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False, indent=2))
