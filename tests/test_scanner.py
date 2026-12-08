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
