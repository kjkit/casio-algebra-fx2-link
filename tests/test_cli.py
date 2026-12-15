"""Contract tests for afx20.cli (specs/05-cli-interface.md)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from afx20.cli import app

runner = CliRunner()


def test_cli_lists_all_commands() -> None:
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0
    for cmd in (
        "version",
        "ports",
        "sniff",
        "backup",
        "restore",
        "send-basic",
        "recv-basic",
        "send-data",
        "recv-data",
        "flash-addin",
        "flash-info",
        "flash-read",
        "flash-write",
        "flash-erase",
        "flash-move",
        "flash-dump-inf1",
        "flash-pack",
        "flash-test-write-hdr",
        "gui",
    ):
        assert cmd in res.output


def test_cli_version() -> None:
    res = runner.invoke(app, ["version"])
    assert res.exit_code == 0
    assert "0.1.0" in res.output


def test_cli_missing_input_returns_exit_code_1(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.txt"
    res = runner.invoke(app, ["send-basic", "--port", "COM5", "--input", str(missing)])
    assert res.exit_code == 1
    assert "File does not exist" in res.output


def test_cli_lang_switch_en_default_and_pl(tmp_path: Path) -> None:
    res_en = runner.invoke(app, ["send-basic", "--help"])
    assert res_en.exit_code == 0
    assert "COM port" in res_en.output

    missing = tmp_path / "missing.txt"
    res_pl = runner.invoke(app, ["--lang", "pl", "send-basic", "--port", "COM5", "--input", str(missing)])
    assert res_pl.exit_code == 1
    assert "Plik nie istnieje" in res_pl.output
