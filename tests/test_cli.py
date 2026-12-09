import json
import shutil
import subprocess
import sysconfig
import zipfile
from importlib.metadata import distribution
from pathlib import Path

import pytest

_COMMANDS = ("scan", "cbom", "assess", "graph")


def _run_cli(name: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    executable = shutil.which(name, path=sysconfig.get_path("scripts"))
    assert executable is not None, f"Missing installed console script {name}"
    return subprocess.run(
        [executable, *map(str, args)], capture_output=True, text=True, check=False
    )


@pytest.fixture(params=["folder", "zip"])
def repository(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    source = "import hashlib\nhashlib.md5(b'fixture')\n"
    if request.param == "zip":
        archive = tmp_path / "example.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("crypto.py", source)
        return archive
    folder = tmp_path / "example"
    folder.mkdir()
    (folder / "crypto.py").write_text(source, encoding="utf-8")
    return folder


def test_installed_distribution_keeps_legacy_name_and_registers_both_commands() -> None:
    package = distribution("ecdat")
    assert package.metadata["Name"] == "ecdat"
    assert "Qyphra" in package.metadata["Summary"]
    commands = {entry.name for entry in package.entry_points if entry.group == "console_scripts"}
    assert {"qyphra", "ecdat"} <= commands


@pytest.mark.parametrize("name", ["qyphra", "ecdat"])
def test_help_and_error_messages_use_invoked_command(name: str, tmp_path: Path) -> None:
    help_result = _run_cli(name, "--help")
    assert help_result.returncode == 0
    assert f"usage: {name} " in help_result.stdout
    assert "Qyphra. Discover. Assess. Evolve." in help_result.stdout
    for command in _COMMANDS:
        subcommand = _run_cli(name, command, "--help")
        assert subcommand.returncode == 0
        assert f"usage: {name} {command} " in subcommand.stdout

    error = _run_cli(name, "graph", tmp_path, "--impact", "absent.py")
    assert error.returncode == 1
    assert error.stdout == ""
    assert error.stderr.startswith(f"{name} graph: impact subject")


@pytest.mark.parametrize("command", _COMMANDS)
def test_alias_payload_parity(command: str, repository: Path, tmp_path: Path) -> None:
    results = []
    raw_outputs = []
    graphml_outputs = []
    for name in ("qyphra", "ecdat"):
        options: list[str | Path] = []
        if command == "graph":
            export = tmp_path / f"{name}.graphml"
            options = ["--impact", "crypto.py", "--graphml", export]
        result = _run_cli(name, command, repository, "--pretty", *options)
        assert result.returncode == 0, result.stderr
        assert result.stderr == ""
        payload = json.loads(result.stdout)
        if command == "scan":
            del payload["generated_at"]
        if command == "cbom":
            del payload["serialNumber"]
            del payload["metadata"]["timestamp"]
        if command == "graph":
            graphml_outputs.append(export.read_bytes())
        results.append(payload)
        raw_outputs.append(result.stdout)

    assert results[0] == results[1]
    if command in {"assess", "graph"}:
        assert raw_outputs[0] == raw_outputs[1]
    if command == "graph":
        assert graphml_outputs[0] == graphml_outputs[1]
