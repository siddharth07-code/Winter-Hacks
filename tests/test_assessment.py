import json
import zipfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import NameOID

from ecdat.assessment import assess_path, assess_report
from ecdat.assessment_models import (
    ClassicalRisk,
    ConfidenceLevel,
    EvidenceRole,
    FindingAssessment,
    Operation,
    QuantumExposure,
    UrgencyLevel,
)
from ecdat.cbom import build_cbom
from ecdat.graph import graph_path
from ecdat.models import CryptoFinding, Primitive, RiskLevel, ScanReport
from ecdat.scanner import scan_path


def _finding(
    algorithm: str,
    operation: str,
    *,
    primitive: Primitive = Primitive.ASYMMETRIC,
    metadata: dict[str, object] | None = None,
    confidence: float = 0.95,
) -> CryptoFinding:
    return CryptoFinding(
        "1.0",
        "ecdat-test",
        "src/app.py",
        10,
        4,
        "python",
        "fixture",
        operation,
        primitive,
        algorithm,
        RiskLevel.HIGH,
        True,
        confidence,
        "fixture call",
        "FIXTURE",
        metadata or {},
    )


def _assess(finding: CryptoFinding) -> FindingAssessment:
    report = ScanReport("/src", [finding], 1, 0, [])
    return assess_report(report).assessments[0]


@pytest.mark.parametrize(
    ("operation", "expected_operation", "points", "alternative", "standard"),
    [
        ("sign", Operation.SIGNING, 10, "ML-DSA", "FIPS 204"),
        ("verify", Operation.VERIFICATION, 0, "SLH-DSA", "FIPS 205"),
        (
            "encrypt",
            Operation.ENCRYPTION,
            10,
            "Reviewed ML-KEM + KDF + AEAD envelope",
            "FIPS 203",
        ),
        (
            "decrypt",
            Operation.DECRYPTION,
            0,
            "Reviewed ML-KEM + KDF + AEAD envelope",
            "FIPS 203",
        ),
        (
            "key_agreement",
            Operation.KEY_AGREEMENT,
            10,
            "ML-KEM in a vetted protocol profile",
            "FIPS 203",
        ),
    ],
)
def test_rsa_migration_matches_operation(
    operation: str, expected_operation: Operation, points: int, alternative: str, standard: str
) -> None:
    item = _assess(_finding("RSA", operation, metadata={"key_size_bits": 2048}))
    assert item.operation == expected_operation
    assert item.classical.algorithm.level == ClassicalRisk.LOW
    assert item.classical.configuration.level == ClassicalRisk.LOW
    assert item.quantum.exposure == QuantumExposure.SUSCEPTIBLE
    assert item.priority.score == 35 + points
    assert item.priority.operation_points == points
    advice = item.recommendations[0]
    assert alternative in advice.alternatives
    assert standard in {reference.identifier for reference in advice.references}
    assert advice.prerequisites and item.confidence.human_review
    if expected_operation in {Operation.ENCRYPTION, Operation.DECRYPTION}:
        assert "ML-KEM" not in advice.alternatives
        assert "AEAD" in advice.rationale and "ciphertext format" in advice.rationale
        assert "KDF" in advice.rationale
    if expected_operation == Operation.VERIFICATION:
        assert any("legacy verification" in step for step in advice.prerequisites)


@pytest.mark.parametrize(
    ("bits", "level", "score", "urgency"),
    [
        (None, ClassicalRisk.UNKNOWN, 40, UrgencyLevel.PLANNED),
        (1023, ClassicalRisk.CRITICAL, 100, UrgencyLevel.IMMEDIATE),
        (1024, ClassicalRisk.HIGH, 95, UrgencyLevel.IMMEDIATE),
        (2047, ClassicalRisk.HIGH, 95, UrgencyLevel.IMMEDIATE),
        (2048, ClassicalRisk.LOW, 40, UrgencyLevel.PLANNED),
    ],
)
def test_rsa_key_generation_thresholds(
    bits: int | None, level: ClassicalRisk, score: int, urgency: UrgencyLevel
) -> None:
    item = _assess(_finding("RSA", "key_generation", metadata={"key_size_bits": bits}))
    assert item.configuration.key_size_bits == bits
    assert item.classical.configuration.level == level
    assert item.priority.score == score
    assert item.priority.level == urgency
    assert item.confidence.level == ConfidenceLevel.LOW
    assert item.confidence.human_review
    assert all(not recommendation.alternatives for recommendation in item.recommendations)


def test_multiple_configuration_risks_are_considered() -> None:
    item = _assess(
        _finding("RSA", "sign", metadata={"key_size_bits": 768, "signature_hash": "SHA1"})
    )
    assert item.classical.configuration.level == ClassicalRisk.CRITICAL
    assert "768-bit" in item.classical.configuration.rationale
    assert "SHA-1" in item.classical.configuration.rationale
    assert item.priority.score == 100


def test_explicit_rsa_key_transport_preserves_decryption_direction() -> None:
    finding = replace(
        _finding("RSA", "decrypt"),
        library="crypto/rsa",
        language="go",
        evidence="rsa.DecryptPKCS1v15SessionKey(rand.Reader, key, ciphertext, sessionKey)",
    )
    assessed = _assess(finding)
    assert assessed.operation == Operation.DECRYPTION
    assert assessed.configuration.key_usage == "key_transport"
    assert assessed.priority.operation_points == 0
    assert assessed.recommendations[0].alternatives == ("ML-KEM in a vetted protocol profile",)
    assert any(
        "previously transported" in step for step in assessed.recommendations[0].prerequisites
    )


def test_ecc_primitive_and_curve_affect_different_axes() -> None:
    signing = _assess(_finding("ECDSA", "sign", metadata={"named_curve": "secp192r1"}))
    agreement = _assess(_finding("ECDH", "key_agreement", metadata={"named_curve": "P-256"}))
    generic = _assess(_finding("Elliptic Curve", "key_generation"))

    assert signing.classical.configuration.level == ClassicalRisk.HIGH
    assert "ML-DSA" in signing.recommendations[-1].alternatives
    assert agreement.classical.configuration.level == ClassicalRisk.LOW
    assert agreement.priority.score == 45
    assert "ML-KEM" in agreement.recommendations[0].alternatives[0]
    assert generic.operation == Operation.KEY_GENERATION
    assert generic.configuration.named_curve is None
    assert generic.quantum.exposure == QuantumExposure.SUSCEPTIBLE
    assert generic.confidence.human_review
    assert not generic.recommendations[0].alternatives


@pytest.mark.parametrize(
    ("setting", "version", "level", "score"),
    [
        ("minimum_version", "TLS 1.0", ClassicalRisk.HIGH, 65),
        ("enabled_protocol", "TLS 1.1", ClassicalRisk.HIGH, 65),
        ("maximum_version", "TLS 1.2", ClassicalRisk.MEDIUM, 40),
        ("minimum_version", "TLS 1.2", ClassicalRisk.LOW, 10),
        ("protocol_version", "TLS 1.3", ClassicalRisk.LOW, 10),
        ("protocol_version", None, ClassicalRisk.UNKNOWN, 0),
    ],
)
def test_tls_uses_observed_setting_only(
    setting: str, version: str | None, level: ClassicalRisk, score: int
) -> None:
    item = _assess(
        _finding(
            "TLS",
            setting,
            primitive=Primitive.PROTOCOL,
            metadata={
                "setting": setting,
                "configured_version": version,
                "negotiated_version": None,
            },
        )
    )
    assert item.configuration.configured_tls_version == version
    assert item.configuration.tls_setting == setting
    assert item.configuration.negotiated_tls_version is None
    assert item.quantum.exposure == QuantumExposure.UNKNOWN
    assert item.classical.configuration.level == level
    assert item.priority.score == score
    assert item.confidence.human_review


def test_legacy_digest_mac_and_modern_aes_mode_recommendations() -> None:
    md5 = _assess(_finding("MD5", "digest", primitive=Primitive.HASH))
    mac = _assess(_finding("MD5", "createHmac", primitive=Primitive.HASH))
    des = _assess(_finding("DES", "encrypt", primitive=Primitive.SYMMETRIC))
    aes = _finding("AES", "encrypt", primitive=Primitive.SYMMETRIC)
    ecb = _assess(replace(aes, metadata={"cipher_mode": "ECB", "key_size_bits": 256}))
    cbc = _assess(replace(aes, metadata={"cipher_mode": "CBC", "key_size_bits": 128}))
    gcm = _assess(replace(aes, metadata={"cipher_mode": "GCM", "key_size_bits": 128}))
    invalid_size = _assess(replace(aes, metadata={"cipher_mode": "GCM", "key_size_bits": 160}))

    assert md5.operation == Operation.HASHING
    assert md5.recommendations[0].alternatives == ("SHA-256", "SHA3-256")
    assert mac.operation == Operation.AUTHENTICATION
    assert mac.recommendations[0].alternatives == ("HMAC-SHA-256",)
    assert mac.priority.score < md5.priority.score
    assert des.recommendations[0].alternatives == ("AES-GCM",)
    assert ecb.classical.algorithm.level == ClassicalRisk.LOW
    assert ecb.classical.configuration.level == ClassicalRisk.HIGH
    assert ecb.priority.score == 75
    assert cbc.classical.configuration.level == ClassicalRisk.MEDIUM
    assert gcm.priority.score == 10 and not gcm.recommendations
    assert gcm.quantum.exposure == QuantumExposure.REDUCED_MARGIN
    assert invalid_size.classical.configuration.level == ClassicalRisk.HIGH
    assert _assess(aes).classical.configuration.level == ClassicalRisk.UNKNOWN


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.699, ConfidenceLevel.LOW), (0.70, ConfidenceLevel.MEDIUM), (0.90, ConfidenceLevel.HIGH)],
)
def test_confidence_does_not_adjust_priority(value: float, expected: ConfidenceLevel) -> None:
    item = _assess(_finding("SHA-256", "digest", primitive=Primitive.HASH, confidence=value))
    assert item.priority.score == 10
    assert item.confidence.level == expected
    assert item.confidence.human_review == (expected != ConfidenceLevel.HIGH)


def test_unknown_and_post_quantum_names_are_conservative() -> None:
    unknown = _assess(_finding("ML-KEM-custom", "key_agreement"))
    pq = _assess(_finding("ML-KEM-768", "key_agreement"))
    assert unknown.classical.algorithm.level == ClassicalRisk.UNKNOWN
    assert unknown.confidence.human_review and unknown.priority.score == 0
    assert pq.quantum.exposure == QuantumExposure.POST_QUANTUM_DESIGN
    assert pq.priority.quantum_points == 0


def test_literals_only_and_default_scan_cbom_regression(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "from cryptography.hazmat.primitives.asymmetric import rsa\n"
        "rsa.generate_private_key(public_exponent=65537, key_size=1024)\n"
        "rsa.generate_private_key(public_exponent=65537, key_size=configured_size)\n"
        "rsa.generate_private_key(65537, 3072)\n",
        encoding="utf-8",
    )
    (tmp_path / "app.ts").write_text(
        'generateKeyPairSync("rsa", {modulusLength: 2048});\n'
        'generateKeyPairSync("rsa", {modulusLength: 1024, ...opts});\n'
        'generateKeyPairSync("rsa", {modulusLength: true});\n'
        'createCipheriv("aes-256-gcm", key, iv);\n',
        encoding="utf-8",
    )
    (tmp_path / "App.java").write_text(
        "import javax.crypto.Cipher;\n"
        'class App { void f() { Cipher.getInstance("AES/ECB/NoPadding"); }}\n',
        encoding="utf-8",
    )
    (tmp_path / "app.go").write_text(
        'package app\nimport "crypto/rsa"\n'
        "func f() { rsa.GenerateMultiPrimeKey(rand.Reader, primes, 3072); "
        "rsa.EncryptOAEP(hash, rand.Reader, key, data, nil) }\n",
        encoding="utf-8",
    )
    scan = scan_path(tmp_path)
    assert not scan.errors
    original = scan.to_dict()
    cbom_options = {"application_name": "demo", "timestamp": "fixed", "serial_number": "fixed"}
    cbom = build_cbom(scan, [], **cbom_options)
    report = assess_report(scan)
    assert scan.to_dict() == original
    assert build_cbom(scan, [], **cbom_options) == cbom

    by_location = {(item.evidence.file, item.evidence.line): item for item in report.assessments}
    assert by_location["app.py", 2].configuration.key_size_bits == 1024
    assert by_location["app.py", 3].configuration.key_size_bits is None
    assert by_location["app.py", 4].configuration.key_size_bits == 3072
    assert by_location["app.ts", 1].configuration.key_size_bits == 2048
    assert by_location["app.ts", 2].configuration.key_size_bits is None
    assert by_location["app.ts", 3].configuration.key_size_bits is None
    assert by_location["app.ts", 4].configuration.cipher_mode == "GCM"
    assert by_location["app.ts", 4].configuration.key_size_bits == 256
    assert by_location["App.java", 2].configuration.cipher_mode == "ECB"
    go = [item for item in report.assessments if item.evidence.file == "app.go"]
    assert {item.configuration.key_size_bits for item in go} == {3072, None}
    encrypt = next(item for item in go if item.operation == Operation.ENCRYPTION)
    assert encrypt.configuration.padding == "OAEP"
    assert "envelope" in encrypt.recommendations[0].alternatives[0]


def test_certificate_public_key_and_signature_have_distinct_assessments(tmp_path: Path) -> None:
    subject_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    issuer_key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Phase 4 test subject")])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Phase 4 test issuer")])
    start = datetime(2020, 1, 1, tzinfo=UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(subject_key.public_key())
        .serial_number(1)
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=1))
        .sign(issuer_key, hashes.SHA256())
    )
    path = tmp_path / "test.pem"
    path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    scan = scan_path(path)
    assert "subject_public_key_size_bits" not in scan.findings[0].metadata
    report = assess_path(path)
    key, signature = report.assessments

    assert key.evidence.finding_id == signature.evidence.finding_id == scan.findings[0].finding_id
    assert key.evidence.occurrence_ref == f"occurrence/{scan.findings[0].finding_id}"
    assert key.role == EvidenceRole.CERTIFICATE_SUBJECT and key.algorithm == "RSA"
    assert key.configuration.key_size_bits == 1024
    assert key.classical.configuration.level == ClassicalRisk.HIGH
    assert key.operation == Operation.UNKNOWN and key.priority.operation_points == 0
    assert key.confidence.level == ConfidenceLevel.LOW and key.confidence.human_review
    assert (
        key.recommendations[0].action == "Rotate or retire the undersized certificate subject key."
    )
    assert signature.role == EvidenceRole.CERTIFICATE_SIGNATURE and signature.algorithm == "ECDSA"
    assert signature.configuration.signature_hash == "SHA-256"
    assert signature.configuration.key_size_bits is None
    assert signature.configuration.named_curve is None
    assert "ML-DSA" in signature.recommendations[0].alternatives
    plan = graph_path(tmp_path).migration_plan
    assert plan is not None
    assert plan.candidate_work_item_count == 1
    assert {item.role for item in plan.candidates} == {
        EvidenceRole.CERTIFICATE_SUBJECT,
        EvidenceRole.CERTIFICATE_SIGNATURE,
    }
    assert not plan.insufficient_evidence


@pytest.mark.parametrize("mixed_usage", [False, True])
def test_certificate_ca_usage_and_rsa_pss_parameters(tmp_path: Path, mixed_usage: bool) -> None:
    subject = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Subject CA")])
    issuer_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Separate issuer")])
    start = datetime(2025, 1, 1, tzinfo=UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(issuer_name)
        .public_key(subject.public_key())
        .serial_number(42)
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, mixed_usage, False, False, True, True, None, None),
            critical=True,
        )
        .sign(
            issuer,
            hashes.SHA256(),
            rsa_padding=padding.PSS(mgf=padding.MGF1(hashes.SHA384()), salt_length=0),
        )
    )
    path = tmp_path / "ca.cer"
    path.write_bytes(certificate.public_bytes(serialization.Encoding.DER))
    (finding,) = scan_path(path).findings
    assert finding.metadata["certificate_ca"] is True
    assert finding.metadata["certificate_path_length"] == 0
    assert finding.metadata["certificate_signature_padding"] == "PSS"
    assert finding.metadata["certificate_signature_hash"] == "sha256"
    assert finding.metadata["certificate_signature_mgf_hash"] == "sha384"
    assert finding.metadata["certificate_signature_salt_length"] == 0
    roles = {item.role: item for item in assess_path(path).assessments}
    subject_assessment = roles[EvidenceRole.CERTIFICATE_SUBJECT]
    signature = roles[EvidenceRole.CERTIFICATE_SIGNATURE]
    assert subject_assessment.configuration.key_size_bits == 2048
    assert subject_assessment.configuration.certificate_ca is True
    assert subject_assessment.configuration.certificate_path_length == 0
    assert "key_cert_sign" in (subject_assessment.configuration.certificate_key_usage or ())
    assert subject_assessment.operation == (
        Operation.UNKNOWN if mixed_usage else Operation.SIGNATURE
    )
    assert subject_assessment.configuration.padding is None
    assert subject_assessment.confidence.human_review
    assert any("permitted use" in reason for reason in subject_assessment.confidence.reasons)
    assert (
        signature.configuration.key_size_bits is None
        and signature.configuration.named_curve is None
    )
    assert (
        signature.configuration.certificate_key_usage is None
        and signature.configuration.certificate_ca is None
    )
    assert signature.configuration.padding == "PSS"
    assert signature.configuration.signature_hash == "SHA-256"
    assert signature.configuration.signature_mgf_hash == "SHA-384"
    assert signature.configuration.signature_salt_length == 0
    assert all("operation or direction" not in reason for reason in signature.confidence.reasons)
    assert any("Issuer key parameters" in reason for reason in signature.confidence.reasons)


def test_folder_zip_and_reordered_reports_are_deterministic(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    source = b'import hashlib\nhashlib.md5(b"test")\nhashlib.sha1(b"test")\n'
    (root / "b.py").write_bytes(source)
    (root / "a.py").write_bytes(source)
    archive = tmp_path / "data.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("b.py", source)
        zipped.writestr("a.py", source)

    result = assess_path(root).to_dict()
    scan = scan_path(root)
    reordered = replace(scan, generated_at="different", findings=list(reversed(scan.findings)))
    assert result == assess_report(reordered).to_dict()
    assert json.dumps(result, sort_keys=True) == json.dumps(
        assess_path(archive).to_dict(), sort_keys=True
    )
    assert [item["evidence"]["file"] for item in result["assessments"]] == [
        "a.py",
        "b.py",
        "a.py",
        "b.py",
    ]
