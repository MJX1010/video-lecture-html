"""从受控源生成 Python wheel 与源代码发行包，并验证实际安装入口。"""
import subprocess
import sys
import tarfile
import zipfile

from agent import ROOT, require
from assets import check_name, expected


def build(version, out):
    py = sys.executable
    require(sys.prefix != sys.base_prefix, "请在独立的 Python 虚拟环境中构建和验证 wheel")
    subprocess.run([py, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=ROOT, check=True)
    subprocess.run([py, "-B", "-m", "build", "--no-isolation", "--outdir", str(out)], cwd=ROOT, check=True)
    wheel, source = (out / name for name in expected(version))
    require(wheel.suffix == ".whl" and source.name.endswith(".tar.gz"), "Python 产物名称错误")
    with tarfile.open(source) as tar:
        for entry in tar:
            check_name(entry.name.rstrip("/"))
            require(entry.isfile() or entry.isdir(), "源码包中包含特殊文件")
    with zipfile.ZipFile(wheel) as f:
        for name in ("vlh/templates/index.html", "vlh/templates/styles.css", "vlh/templates/talk.html", "vlh/cli.py"):
            require(name in f.namelist(), "wheel 缺少 " + name)
    subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps", "--force-reinstall",
                    str(wheel)], cwd=out, check=True)
    run = subprocess.run([py, "-I", "-B", "-m", "vlh", "--version"], cwd=out, check=True, capture_output=True)
    require(run.stdout.decode().strip() == f"video-lecture-html {version}", "已安装的 CLI 版本与版本标签不一致")
