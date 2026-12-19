from pathlib import Path

from ecdat.models import RiskLevel
from ecdat.scanner import scan_path

FIXTURES = Path(__file__).parent / "fixtures"


def test_scans_python_and_typescript_with_provenance() -> None:
    report = scan_path(FIXTURES)

    assert report.scanned_files == 4
    assert report.errors == []
    algorithms = [
        finding.algorithm
        for finding in report.findings
        if finding.language in {"python", "typescript"}
    ]
    assert algorithms.count("MD5") == 1
    assert algorithms.count("SHA-1") == 2
    assert algorithms.count("SHA-256") == 2
    assert algorithms.count("AES") == 2
    assert algorithms.count("DES") == 1
    assert algorithms.count("RSA") == 2
    assert all(finding.line > 0 for finding in report.findings)
    assert all(finding.evidence for finding in report.findings)
    assert len({finding.finding_id for finding in report.findings}) == len(report.findings)


def test_scans_java_standard_library_factories() -> None:
    report = scan_path(FIXTURES / "JavaCrypto.java")

    assert report.scanned_files == 1
    assert report.errors == []
    assert {finding.language for finding in report.findings} == {"java"}
    assert {finding.file for finding in report.findings} == {"JavaCrypto.java"}
    assert [(f.line, f.library, f.operation, f.algorithm) for f in report.findings] == [
        (8, "java.security.MessageDigest", "digest", "SHA-256"),
        (9, "javax.crypto.Cipher", "construct", "AES"),
        (10, "javax.crypto.Cipher", "construct", "3DES"),
        (11, "java.security.Signature", "construct", "RSA"),
        (12, "java.security.KeyPairGenerator", "key_generation", "RSA"),
        (22, "java.security.Signature", "signature", "ECDSA"),
        (23, "java.security.KeyPairGenerator", "key_generation", "Elliptic Curve"),
    ]
    digest = report.findings[0]
    assert digest.column == 9
    assert digest.evidence == 'MessageDigest.getInstance("SHA-256", "SUN")'
    assert digest.rule_id == "HASH-SHA256"


def test_scans_go_standard_library_calls_and_resolves_aliases() -> None:
    report = scan_path(FIXTURES / "go_crypto.go")

    assert report.scanned_files == 1
    assert report.errors == []
    assert {finding.language for finding in report.findings} == {"go"}
    assert {finding.file for finding in report.findings} == {"go_crypto.go"}
    assert [(f.line, f.library, f.operation, f.algorithm) for f in report.findings] == [
        (14, "crypto/md5", "digest", "MD5"),
        (15, "crypto/sha1", "construct", "SHA-1"),
        (16, "crypto/sha256", "digest", "SHA-256"),
        (17, "crypto/sha256", "construct", "SHA-224"),
        (18, "crypto/aes", "construct", "AES"),
        (19, "crypto/des", "construct", "DES"),
        (20, "crypto/des", "construct", "3DES"),
        (21, "crypto/rsa", "key_generation", "RSA"),
        (22, "crypto/rsa", "sign", "RSA"),
        (23, "crypto/rsa", "verify", "RSA"),
        (24, "crypto/rsa", "encrypt", "RSA"),
        (25, "crypto/rsa", "decrypt", "RSA"),
    ]
    digest = report.findings[2]
    assert digest.column == 9
    assert digest.evidence == "digest.Sum256(data)"
    assert digest.rule_id == "HASH-SHA256"


def test_assigns_initial_risk_and_quantum_flags() -> None:
    findings = scan_path(FIXTURES).findings
    by_algorithm = {finding.algorithm: finding for finding in findings}

    assert by_algorithm["MD5"].risk is RiskLevel.CRITICAL
    assert by_algorithm["DES"].risk is RiskLevel.CRITICAL
    assert by_algorithm["RSA"].risk is RiskLevel.HIGH
    assert by_algorithm["RSA"].quantum_vulnerable is True
    assert by_algorithm["AES"].risk is RiskLevel.LOW


def test_serialized_report_has_stable_contract() -> None:
    payload = scan_path(FIXTURES).to_dict()

    assert payload["schema_version"] == "1.0"
    assert payload["summary"]["findings"] == len(payload["findings"])
    assert payload["findings"][0]["schema_version"] == "1.0"
    assert "finding_id" in payload["findings"][0]


def test_phase10d_generalizable_detection_and_unseen_negatives(tmp_path: Path) -> None:
    # Unseen Python cases: aliases, decrepit TripleDES, dynamic variable negative, custom class neg.
    py_file = tmp_path / "extra.py"
    py_file.write_text(
        "import hashlib as h\n"
        "from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES\n"
        "def run(data: bytes, alg: str) -> None:\n"
        "    h.new('sha-256', data)\n"
        "    h.new(name='md5', data=data)\n"
        "    TripleDES(b'k' * 16)\n"
        "    h.new(alg, data)\n"
        "class Fake:\n"
        "    def TripleDES(self, x): return x\n"
        "Fake().TripleDES(b'not-crypto')\n",
        encoding="utf-8",
    )
    py_findings = scan_path(py_file).findings
    assert [(f.line, f.algorithm, f.operation) for f in py_findings] == [
        (4, "SHA-256", "digest"),
        (5, "MD5", "digest"),
        (6, "3DES", "construct"),
    ]

    # Unseen JS/TS cases: mode variants, WebCrypto RSA-PSS/OAEP, shadowed/local object negatives.
    js_file = tmp_path / "extra.js"
    js_file.write_text(
        "const c = require('node:crypto');\n"
        "const local = { createCipheriv: () => null, createHash: () => null };\n"
        "const { createHash: customHash } = require('./my-utils');\n"
        "function run(k, iv, d) {\n"
        "  c.createCipheriv('des-ede3-cbc', k, iv);\n"
        "  c.createCipheriv('aes-192-ctr', k, iv);\n"
        "  c.createCipheriv('des-cbc', k, iv);\n"
        "  local.createHash('sha1');\n"
        "  local.createCipheriv('aes-256-gcm', k, iv);\n"
        "  customHash('md5');\n"
        "}\n",
        encoding="utf-8",
    )
    js_findings = scan_path(js_file).findings
    assert [(f.line, f.algorithm, f.operation) for f in js_findings] == [
        (5, "3DES", "encrypt"),
        (6, "AES", "encrypt"),
        (7, "DES", "encrypt"),
    ]

    ts_file = tmp_path / "extra.ts"
    ts_file.write_text(
        "export async function run(k: CryptoKey, data: BufferSource) {\n"
        "  await crypto.subtle.generateKey("
        "{ name: 'RSA-PSS', modulusLength: 4096 }, false, ['sign']);\n"
        "  await crypto.subtle.encrypt({ name: 'RSA-OAEP' }, k, data);\n"
        "  const helper = { digest: (a: string) => a };\n"
        "  helper.digest('SHA-1');\n"
        "}\n",
        encoding="utf-8",
    )
    ts_findings = scan_path(ts_file).findings
    assert [(f.line, f.algorithm, f.operation) for f in ts_findings] == [
        (2, "RSA", "key_generation"),
        (3, "RSA", "encrypt"),
    ]
    assert ts_findings[0].metadata == {"key_size_bits": 4096}

    # Unseen Java cases: PBKDF2WithHmacSHA512 positive, unknown KDF negative.
    java_file = tmp_path / "Extra.java"
    java_file.write_text(
        "import javax.crypto.SecretKeyFactory;\n"
        "public class Extra {\n"
        "  void f() throws Exception {\n"
        "    SecretKeyFactory.getInstance(\"PBKDF2WithHmacSHA512\");\n"
        "    SecretKeyFactory.getInstance(\"AES\");\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    java_findings = scan_path(java_file).findings
    assert [(f.line, f.algorithm, f.operation) for f in java_findings] == [
        (4, "PBKDF2", "key_derivation"),
    ]

    # Unseen Go cases: chained ecdh.X25519().GenerateKey (no duplicate!), standalone ecdh.P384().
    go_file = tmp_path / "extra.go"
    go_file.write_text(
        "package extra\n"
        "import (\n"
        '    "crypto/dsa"\n'
        '    "crypto/ecdh"\n'
        ")\n"
        "func run(priv *dsa.PrivateKey) {\n"
        "    _, _ = ecdh.X25519().GenerateKey(nil)\n"
        "    _ = ecdh.P384()\n"
        "    _, _, _ = dsa.Sign(nil, priv, nil)\n"
        "}\n",
        encoding="utf-8",
    )
    go_findings = scan_path(go_file).findings
    assert [(f.line, f.algorithm, f.operation) for f in go_findings] == [
        (7, "ECDH", "key_generation"),
        (8, "ECDH", "configure_curve"),
        (9, "DSA", "sign"),
    ]


def test_scan_all_defers_numpy_and_retrieval_without_local_corpus(tmp_path: Path) -> None:
    import shutil
    import subprocess
    import sysconfig

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("import hashlib\nhashlib.md5(b'x')\n", encoding="utf-8")
    exe = shutil.which("python", path=sysconfig.get_path("scripts"))
    assert exe is not None
    check = subprocess.run(
        [
            exe,
            "-c",
            (
                "import sys; import ecdat.cli as cli; "
                f"sys.argv = ['qyphra', 'scan', {str(repo)!r}, '--all', "
                f"'-d', {str(tmp_path / 'absent')!r}, '-q']; "
                "assert cli.main() == 0; "
                "assert 'numpy' not in sys.modules; "
                "assert 'ecdat.retrieval' not in sys.modules"
            ),
        ],
        capture_output=True,
        text=True,
    )
    assert check.returncode == 0, check.stderr
