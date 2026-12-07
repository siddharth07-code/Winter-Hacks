from pathlib import Path

from ecdat.models import RiskLevel
from ecdat.scanner import scan_path

FIXTURES = Path(__file__).parent / "fixtures"


def test_scans_python_and_typescript_with_provenance() -> None:
    report = scan_path(FIXTURES)

    assert report.scanned_files == 2
    assert report.errors == []
    algorithms = [finding.algorithm for finding in report.findings]
    assert algorithms.count("MD5") == 1
    assert algorithms.count("SHA-1") == 2
    assert algorithms.count("SHA-256") == 2
    assert algorithms.count("AES") == 2
    assert algorithms.count("DES") == 1
    assert algorithms.count("RSA") == 2
    assert all(finding.line > 0 for finding in report.findings)
    assert all(finding.evidence for finding in report.findings)
    assert len({finding.finding_id for finding in report.findings}) == len(report.findings)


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
