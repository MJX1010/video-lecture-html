from typer.testing import CliRunner

from vlh import __version__
from vlh.cli import app

runner = CliRunner()


def test_help():
    r = runner.invoke(app, ["--help"])
    assert r.exit_code == 0
    assert "process" in r.stdout
    assert "batch" in r.stdout


def test_version():
    r = runner.invoke(app, ["--version"])
    assert r.exit_code == 0
    assert r.stdout.strip() == f"video-lecture-html {__version__}"
