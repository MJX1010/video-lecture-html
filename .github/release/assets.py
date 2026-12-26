"""验证仓库指定的产物，生成可独立复核的校验文件。"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath

from agent import CONFIG, HERE, ROOT, git, release_record, require, version_key

RECEIPT = "release.json"
SUMS = "SHA256SUMS.txt"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_name(name):
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and path.as_posix() == name and ".." not in path.parts
            and not re.search(r"[:\\\x00-\x1f]", name), f"非法归档路径 {name}")
    require(not any(p.casefold() in {".git", ".svn", ".venv", "node_modules", "__pycache__", ".ssh",
                                     ".aws", "private", "secrets", "appdata", "data"} for p in path.parts),
            f"本机数据目录 {name}")
    require(not re.search(r"(?i)(^|/)(?:\.env(?:[.].*)?|service\.json|svn_manager_config\.json|"
                          r"AGENTS\.md|CLAUDE\.md|GEMINI\.md)$|\.(?:key|pem|p12|pfx|jks|keystore|db|sqlite|log|pyc|lnk|url|pif|website)$", name),
            f"本机配置或凭据 {name}")


def check_file(path):
    require(path.is_file() and not path.is_symlink() and path.resolve() == path.absolute()
            and path.stat().st_nlink == 1,
            f"文件缺失或包含链接 {path}")


def archive(target, files):
    """调用方列明每个包内相对路径与源文件，保持顺序和时间戳稳定。"""
    require(files and len(files) == len({p.casefold() for p in files}), "归档为空或文件名冲突")
    for name, path in files.items():
        check_name(name)
        check_file(path)
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as dest:
        for name, path in sorted(files.items()):
            entry = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            entry.external_attr = (0o100755 if name.endswith((".sh", ".exe")) else 0o100644) << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.file_size = path.stat().st_size
            with path.open("rb") as src, dest.open(entry, "w") as output:
                shutil.copyfileobj(src, output, length=1024 * 1024)


def files_from_git(folder, extensions):
    paths = git("ls-files", "-z", "--", folder).rstrip("\0").split("\0")
    return [ROOT / name for name in paths if name and Path(name).suffix in extensions]


def expected(version):
    version_key(version)
    names = [n.format(version=version) for n in CONFIG["assets"]]
    require(names and len(names) == len({n.casefold() for n in names}), "制品名称为空或重复")
    for n in names:
        require(re.fullmatch(r"[A-Za-z0-9_.-]+", n) and version in n and n not in (RECEIPT, SUMS),
                "制品名必须包含版本且不能包含目录")
    return sorted(names)


def inspect_payload(path):
    check_file(path)
    require(path.stat().st_size > 0, f"空制品 {path.name}")
    if path.suffix in (".zip", ".whl"):
        with zipfile.ZipFile(path) as z:
            seen = set()
            for item in z.infolist():
                name = item.filename.rstrip("/")
                check_name(name)
                require(name.casefold() not in seen, "压缩包存在重复路径")
                require((item.external_attr >> 16) & 0o170000 != 0o120000, "压缩包含链接")
                seen.add(name.casefold())
            require(seen and z.testzip() is None, f"压缩包受损 {path.name}")
    if path.suffix == ".exe":
        with path.open("rb") as f:
            require(f.read(2) == b"MZ", "可执行文件头错误")


def metadata(out, version, head):
    result = []
    for name in expected(version):
        path = out / name
        inspect_payload(path)
        result.append({"name": name, "size": path.stat().st_size, "sha256": sha(path)})
    return {"repository": CONFIG["repository"], "commit": head, "version": version, "artifacts": result}


def checksum_text(data, receipt):
    lines = [f"{a['sha256']}  {a['name']}" for a in data["artifacts"]]
    return "\n".join([*lines, f"{sha(receipt)}  {RECEIPT}", ""])


def seal(out, version, head):
    require({p.name for p in out.iterdir()} == set(expected(version)), "制品目录包含额外文件或缺失项")
    data = metadata(out, version, head)
    with (out / RECEIPT).open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    with (out / SUMS).open("x", encoding="utf8", newline="\n") as f:
        f.write(checksum_text(data, out / RECEIPT))
    return verify(out, version, head)


def verify(out, version, head):
    names = [*expected(version), RECEIPT, SUMS]
    require({p.name for p in out.iterdir()} == set(names), "制品文件集合不匹配")
    for n in names:
        check_file(out / n)
    data = metadata(out, version, head)
    require(json.loads((out / RECEIPT).read_bytes()) == data, "制品摘要、仓库、版本或提交不匹配")
    require((out / SUMS).read_bytes() == checksum_text(data, out / RECEIPT).encode(), "校验文件不匹配")
    return {name: sha(out / name) for name in names}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--preview", action="store_true", help="仅在预检中使用首版或当前版本")
    args = parser.parse_args()
    out = args.out.absolute()
    require(out.resolve() == out, "输出目录含链接")
    head = git("rev-parse", "HEAD")
    if args.preview:
        from agent import LOG, header, read_at
        current = header(read_at(head, LOG))
        version = current[0] if current else CONFIG["initial"]
    else:
        version = release_record(head)["version"]
    if args.action == "build":
        require(not git("status", "--porcelain", "--untracked-files=normal"), "请在干净的独立工作副本构建")
        require(not out.is_relative_to(ROOT), "输出目录须位于工作副本外")
        out.mkdir(exist_ok=False, parents=True)
        spec = importlib.util.spec_from_file_location("tool_build", HERE / "build.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.build(version, out)
        require(not git("diff", "--name-only", "HEAD") and git("rev-parse", "HEAD") == head,
                "构建期间源码或版本发生变化")
        checks = seal(out, version, head)
    else:
        checks = verify(out, version, head)
    print(json.dumps({"version": version, "commit": head, "sha256": checks}, indent=2))


if __name__ == "__main__":
    main()
