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


def test_installed_qyphra_distribution_registers_both_commands() -> None:
    package = distribution("qyphra")
    assert package.metadata["Name"] == "qyphra"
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


_SYNTHETIC_RFC = (
    b"Request for Comments: 6151\n"
    b"1.  MD5 Security Considerations\n"
    b"MD5 is no longer acceptable where collision resistance is required.\n"
)


def _build_synthetic_corpus(root: Path) -> Path:
    from ecdat.corpus import ingest
    from ecdat.retrieval import build_index

    ingest(root, ["rfc-6151"], fetch=lambda _: _SYNTHETIC_RFC)
    build_index(root)
    return root


def _make_repo(path: Path) -> Path:
    path.mkdir(exist_ok=True)
    (path / "crypto.py").write_text("import hashlib\nhashlib.md5(b'fixture')\n", encoding="utf-8")
    (path / "requirements.txt").write_text("cryptography>=51\n", encoding="utf-8")
    return path


def _make_rsa_cert_repo(path: Path) -> Path:
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    path.mkdir(exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "fixture.invalid")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    (path / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return path


@pytest.mark.parametrize("name", ["qyphra", "ecdat"])
def test_version_flag(name: str) -> None:
    result = _run_cli(name, "--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"{name} {distribution('qyphra').version}"
    assert result.stderr == ""


def test_default_target_is_current_directory(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    executable = shutil.which("qyphra", path=sysconfig.get_path("scripts"))
    assert executable is not None
    result = subprocess.run([executable, "scan"], cwd=repo, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["summary"]["scanned_files"] == 1
    assert payload["findings"][0]["algorithm"] == "MD5"


def test_scan_all_runs_single_pass_and_handles_missing_corpus_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import socket
    import sys

    import ecdat.cli as cli

    repo = _make_repo(tmp_path / "repo")
    missing_corpus = tmp_path / "absent-corpus"
    calls = {"prepare": 0, "collect": 0, "deps": 0}
    orig_prepare = cli.prepare_repository
    orig_collect = cli.collect_inputs
    orig_deps = cli.discover_dependencies

    def wrapped_prepare(*args, **kwargs):
        calls["prepare"] += 1
        return orig_prepare(*args, **kwargs)

    def wrapped_collect(*args, **kwargs):
        calls["collect"] += 1
        return orig_collect(*args, **kwargs)

    def wrapped_deps(*args, **kwargs):
        calls["deps"] += 1
        return orig_deps(*args, **kwargs)

    def forbid_network(*args, **kwargs):
        raise AssertionError("scan --all must never open network connections")

    monkeypatch.setattr(cli, "prepare_repository", wrapped_prepare)
    monkeypatch.setattr(cli, "collect_inputs", wrapped_collect)
    monkeypatch.setattr(cli, "discover_dependencies", wrapped_deps)
    monkeypatch.setattr(socket, "create_connection", forbid_network)
    monkeypatch.setattr(
        sys, "argv", ["qyphra", "scan", str(repo), "--all", "-d", str(missing_corpus)]
    )

    exit_code = cli.main()
    captured = capsys.readouterr()
    assert exit_code == 0
    assert calls == {"prepare": 1, "collect": 1, "deps": 1}
    assert "guidance unavailable" in captured.err
    bundle = json.loads(captured.out)
    assert bundle["schema_version"] == "1.0"
    assert set(bundle) == {
        "schema_version",
        "findings",
        "assessment",
        "graph",
        "cbom",
        "guidance",
        "guidance_status",
    }
    assert bundle["guidance"] is None
    assert bundle["guidance_status"]["available"] is False
    assert bundle["cbom"]["specVersion"] == "1.6"


def test_scan_all_out_dir_corpus_overwrite_and_containment_guards(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    corpus = _build_synthetic_corpus(tmp_path / "corpus")
    out_dir = tmp_path / "artifacts"
    graphml_file = tmp_path / "artifacts" / "graph.graphml"

    # Reject output directory inside target directory.
    inside = _run_cli("qyphra", "scan", repo, "--all", "--out-dir", repo / "out")
    assert inside.returncode == 1
    assert "inside scanned directory" in inside.stderr
    assert "Traceback" not in inside.stderr

    # Write all artifacts including guidance and GraphML.
    first = _run_cli(
        "qyphra",
        "scan",
        repo,
        "--all",
        "--out-dir",
        out_dir,
        "-d",
        corpus,
        "-n",
        "demo-app",
        "-i",
        "crypto.py",
        "-g",
        graphml_file,
        "-p",
    )
    assert first.returncode == 0, first.stderr
    manifest = json.loads(first.stdout)
    assert manifest["guidance_status"]["available"] is True
    for name in ("findings.json", "assessment.json", "graph.json", "cbom.json", "guidance.json"):
        assert (out_dir / name).is_file()
    assert graphml_file.is_file()
    cbom_data = json.loads((out_dir / "cbom.json").read_text(encoding="utf-8"))
    assert cbom_data["metadata"]["component"]["name"] == "demo-app"

    # Refuse overwrite without --force.
    blocked = _run_cli("qyphra", "scan", repo, "--all", "--out-dir", out_dir, "-d", corpus)
    assert blocked.returncode == 1
    assert "refusing to overwrite" in blocked.stderr
    assert "--force" in blocked.stderr

    # Allow overwrite with --force.
    overwritten = _run_cli(
        "qyphra", "scan", repo, "--all", "--out-dir", out_dir, "-d", corpus, "--force"
    )
    assert overwritten.returncode == 0, overwritten.stderr


def test_scan_flag_combination_errors_and_quiet_mode(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    missing_corpus = tmp_path / "no-corpus"

    for bad_args in (
        ("scan", repo, "--out-dir", tmp_path / "out"),
        ("scan", repo, "--force"),
        ("scan", repo, "--name", "app"),
        ("scan", repo, "-d", missing_corpus),
        ("scan", repo, "--all", "--out-dir", tmp_path / "out", "-o", tmp_path / "bundle.json"),
    ):
        res = _run_cli("qyphra", *bad_args)
        assert res.returncode == 2
        assert "Traceback" not in res.stderr

    quiet = _run_cli("qyphra", "-q", "scan", repo, "--all", "-d", missing_corpus)
    assert quiet.returncode == 0
    assert quiet.stderr == ""
    assert json.loads(quiet.stdout)["guidance"] is None


def test_guide_accepts_repo_zip_and_findings_json_and_missing_corpus(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    archive = tmp_path / "repo.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.write(repo / "crypto.py", "crypto.py")
    scan_json = tmp_path / "scan.json"
    corpus = _build_synthetic_corpus(tmp_path / "corpus")

    saved = _run_cli("qyphra", "scan", repo, "-o", scan_json)
    assert saved.returncode == 0

    for target in (repo, archive, scan_json):
        res = _run_cli("qyphra", "guide", target, "-d", corpus, "-p")
        assert res.returncode == 0, res.stderr
        payload = json.loads(res.stdout)
        assert payload["schema_version"] == "1.0"
        assert "action" in payload["findings"][0]

    ev = _run_cli("qyphra", "guide", repo, "-d", corpus, "--evidence", "-m", "bm25", "-l", "3")
    assert ev.returncode == 0, ev.stderr
    ev_payload = json.loads(ev.stdout)
    assert ev_payload["method"] == "bm25"

    missing = _run_cli("qyphra", "guide", repo, "-d", tmp_path / "missing")
    assert missing.returncode == 1
    assert "Traceback" not in missing.stderr
    assert missing.stderr.startswith("qyphra guide:")


def test_summary_format_preserves_stdout_and_reports_certificate_metadata(tmp_path: Path) -> None:
    cert_repo = _make_rsa_cert_repo(tmp_path / "certs")
    corpus = _build_synthetic_corpus(tmp_path / "corpus")

    for args, expected in (
        (("scan", cert_repo, "-f", "summary"), "Files: 1 scanned"),
        (("scan", cert_repo, "--all", "-d", corpus, "-f", "summary"), "Guidance: available"),
        (("assess", cert_repo, "-f", "summary"), "Files: 1 scanned"),
        (("graph", cert_repo, "-f", "summary"), "Nodes:"),
        (("cbom", cert_repo, "-n", "cert-app", "-f", "summary"), "Application: cert-app"),
        (("guide", cert_repo, "-d", corpus, "-f", "summary"), "Items:"),
    ):
        res = _run_cli("qyphra", *args)
        assert res.returncode == 0, res.stderr
        assert "summary" in res.stdout.lower()
        assert expected in res.stdout

    bundle = _run_cli("qyphra", "scan", cert_repo, "--all", "-d", corpus)
    assert bundle.returncode == 0, bundle.stderr
    assessments = json.loads(bundle.stdout)["assessment"]["assessments"]
    assert any(item["configuration"].get("key_size_bits") == 1024 for item in assessments)


def test_corpus_directory_placement_aliases_and_legacy_defaults(tmp_path: Path) -> None:
    corpus = _build_synthetic_corpus(tmp_path / "corpus")
    repo = _make_repo(tmp_path / "repo")
    scan_json = tmp_path / "scan.json"
    assert _run_cli("qyphra", "scan", repo, "-o", scan_json).returncode == 0

    before = _run_cli("qyphra", "corpus", "-d", corpus, "search", "MD5", "-l", "2")
    after = _run_cli("qyphra", "corpus", "search", "MD5", "-d", corpus, "-l", "2")
    assert before.returncode == 0 and after.returncode == 0
    assert json.loads(before.stdout) == json.loads(after.stdout)
    assert json.loads(before.stdout)["method"] == "hybrid"

    # Legacy corpus evidence keeps bm25 default.
    ev = _run_cli("qyphra", "corpus", "evidence", scan_json, "-d", corpus)
    assert ev.returncode == 0, ev.stderr
    assert json.loads(ev.stdout)["method"] == "bm25"

    # sync/eval aliases parse and execute help cleanly.
    for action in ("sync", "eval"):
        h = _run_cli("qyphra", "corpus", action, "--help")
        assert h.returncode == 0


def test_actionable_errors_without_tracebacks_and_legacy_cbom_exit_code(tmp_path: Path) -> None:
    absent = tmp_path / "does-not-exist"
    for cmd in ("scan", "assess", "graph", "cbom", "guide"):
        res = _run_cli("qyphra", cmd, absent)
        assert res.returncode == 1
        assert "Traceback" not in res.stderr
        assert "path not found" in res.stderr
        assert res.stderr.startswith(f"qyphra {cmd}:")

    bad_zip = tmp_path / "corrupt.zip"
    bad_zip.write_bytes(b"not a zip")
    res = _run_cli("qyphra", "scan", bad_zip)
    assert res.returncode == 1
    assert "Traceback" not in res.stderr

    # Recoverable scan error: cbom preserves legacy exit 0 while scan exits 1.
    err_repo = tmp_path / "err_repo"
    err_repo.mkdir()
    (err_repo / "broken.py").write_bytes(b"\xff\xfe\x00invalid")
    assert _run_cli("qyphra", "scan", err_repo).returncode == 1
    cbom_res = _run_cli("qyphra", "cbom", err_repo)
    assert cbom_res.returncode == 0
    assert json.loads(cbom_res.stdout)["bomFormat"] == "CycloneDX"


@pytest.mark.parametrize("name", ["qyphra", "ecdat"])
@pytest.mark.parametrize(
    "flags",
    [
        ("--once", "--reconcile-dlq"),
        ("-c", "2", "--once"),
        ("-c", "2", "--reconcile-dlq"),
        ("-c", "0"),
    ],
)
def test_worker_rejects_conflicting_or_invalid_arguments(name: str, flags: tuple[str, ...]) -> None:
    res = _run_cli(name, "worker", *flags)
    assert res.returncode == 2
    assert res.stderr.startswith(f"usage: {name} worker")
