import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from ecdat.cbom import generate_cbom
from ecdat.ingestion import IngestionLimits
from ecdat.models import Primitive
from ecdat.scanner import scan_path

_PYTHON = """\
import ssl as transport
from ssl import TLSVersion as Versions
from cryptography.hazmat.primitives.asymmetric import ec as keys
from cryptography.hazmat.primitives.asymmetric.ec import ECDSA as signature
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from fake import ec

def configured(limit):
    context = transport.SSLContext(transport.PROTOCOL_TLSv1_2)
    context.minimum_version = Versions.TLSv1_3
    context.maximum_version = limit
    keys.generate_private_key(keys.SECP384R1())
    signature(digest)
    keys.ECDH()
    keys.generate_private_key(chosen_curve)
    X25519PrivateKey.generate()
    ec.generate_private_key(ec.SECP256R1())
    fake.minimum_version = Versions.TLSv1_1
    # keys.ECDH() and context.minimum_version = Versions.TLSv1

def unrelated(keys, context):
    keys.ECDH()
    context.minimum_version = Versions.TLSv1
"""

_TYPESCRIPT = """\
import nodeCrypto, { webcrypto as wc } from "node:crypto";
import { createServer as serve } from "node:tls";
import { createECDH as fakeAgreement } from "example";
import * as fakeTLS from "example/tls";
const { createSecureContext: makeContext } = require("tls");

nodeCrypto.generateKeyPairSync("ec", { namedCurve: "prime256v1" });
nodeCrypto.createECDH("secp256k1");
wc.subtle.generateKey({ name: "ECDSA", namedCurve: "P-384" }, true, ["sign"]);
crypto.subtle.deriveBits({ name: "ECDH", public: otherKey }, privateKey, 256);
globalThis.crypto.subtle.verify("ECDSA", key, signature, data);
serve({ minVersion: "TLSv1.2", key: "private-key-canary" });
makeContext({ secureProtocol: "TLSv1_1_method", maxVersion: "TLSv1.3" });
serve({ minVersion: runtimeVersion });
serve({ minVersion: "TLSv1", ...otherOptions });
fakeAgreement("secp256k1");
fakeTLS.createServer({ minVersion: "TLSv1" });
mock.subtle.generateKey({ name: "ECDSA", namedCurve: "P-521" }, true, []);
// crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-521" }, true, []);
const comment = 'nodeCrypto.createECDH("secp521r1")';
"""

_JAVASCRIPT = """\
const { createECDH: agree, generateKeyPairSync: createKeys } = require("crypto");
const tls = require("node:tls");
const crypto = require("example/crypto");
agree("prime256v1");
createKeys("x25519");
globalThis.crypto.subtle.sign({ name: "ECDSA" }, key, data);
tls.connect(443, "localhost", { minVersion: "TLSv1.3" });
crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-521" }, true, []);
"""

_JAVA = """\
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import javax.crypto.KeyAgreement;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import other.SSLContext;

class CryptoExample {
    void configure(SSLSocket socket) throws Exception {
        KeyPairGenerator.getInstance("EC");
        new ECGenParameterSpec("secp256r1");
        Signature.getInstance("SHA256withECDSA");
        KeyAgreement.getInstance("ECDH");
        javax.net.ssl.SSLContext.getInstance("TLSv1.2");
        var parameters = new SSLParameters();
        parameters.setProtocols(new String[] {"TLSv1.2", "TLSv1.3"});
        socket.setEnabledProtocols(new String[] {"TLSv1.3"});
        SSLContext.getInstance("TLSv1");
        javax.net.ssl.SSLContext.getInstance("TLS");
        pretend.setProtocols(new String[] {"TLSv1"});
        // KeyAgreement.getInstance("ECDH");
    }
}
"""

_GO = """\
package example
import (
    agree "crypto/ecdh"
    "crypto/ecdsa"
    "crypto/elliptic"
    transport "crypto/tls"
    fake "example.org/tls"
)
func configure(key *agree.PrivateKey, config *transport.Config, fakeKey *fake.PrivateKey) {
    _, _ = ecdsa.GenerateKey(elliptic.P384(), random)
    _, _ = ecdsa.SignASN1(random, privateKey, data)
    _, _ = agree.X25519().GenerateKey(random)
    _, _, _ = elliptic.GenerateKey(elliptic.P256(), random)
    _ = &transport.Config{MinVersion: transport.VersionTLS12, MaxVersion: 0x0304}
    _ = &transport.Config{MinVersion: runtimeVersion}
    _ = &fake.Config{MinVersion: transport.VersionTLS10}
    _ = fake.GenerateKey(elliptic.P521(), random)
    _, _ = key.ECDH(peerKey)
    _, _ = fakeKey.ECDH(peerKey)
    config.MinVersion = transport.VersionTLS13
    // _, _ = agree.P256().GenerateKey(random)
}
"""


@pytest.mark.parametrize(
    ("filename", "source", "ecc", "tls"),
    [
        (
            "app.py",
            _PYTHON,
            [
                ("Elliptic Curve", "key_generation", "secp384r1"),
                ("ECDSA", "signature", None),
                ("ECDH", "key_agreement", None),
                ("Elliptic Curve", "key_generation", None),
                ("ECDH", "key_generation", "x25519"),
            ],
            [("protocol_version", "TLS 1.2"), ("minimum_version", "TLS 1.3")],
        ),
        (
            "app.ts",
            _TYPESCRIPT,
            [
                ("Elliptic Curve", "key_generation", "secp256r1"),
                ("ECDH", "key_agreement", "secp256k1"),
                ("ECDSA", "key_generation", "secp384r1"),
                ("ECDH", "key_agreement", None),
                ("ECDSA", "verify", None),
            ],
            [
                ("minimum_version", "TLS 1.2"),
                ("maximum_version", "TLS 1.3"),
                ("protocol_version", "TLS 1.1"),
            ],
        ),
        (
            "app.cjs",
            _JAVASCRIPT,
            [
                ("ECDH", "key_agreement", "secp256r1"),
                ("ECDH", "key_generation", "x25519"),
                ("ECDSA", "sign", None),
            ],
            [("minimum_version", "TLS 1.3")],
        ),
        (
            "App.java",
            _JAVA,
            [
                ("Elliptic Curve", "key_generation", None),
                ("Elliptic Curve", "configure_curve", "secp256r1"),
                ("ECDSA", "signature", None),
                ("ECDH", "key_agreement", None),
            ],
            [
                ("protocol_version", "TLS 1.2"),
                ("enabled_protocol", "TLS 1.2"),
                ("enabled_protocol", "TLS 1.3"),
                ("enabled_protocol", "TLS 1.3"),
            ],
        ),
        (
            "app.go",
            _GO,
            [
                ("ECDSA", "key_generation", "secp384r1"),
                ("ECDSA", "sign", None),
                ("ECDH", "key_generation", "x25519"),
                ("Elliptic Curve", "key_generation", "secp256r1"),
                ("ECDH", "key_agreement", None),
            ],
            [
                ("minimum_version", "TLS 1.2"),
                ("maximum_version", "TLS 1.3"),
                ("minimum_version", "TLS 1.3"),
            ],
        ),
    ],
)
def test_ecc_and_tls_patterns(
    tmp_path: Path,
    filename: str,
    source: str,
    ecc: list[tuple[str, str, str | None]],
    tls: list[tuple[str, str]],
) -> None:
    target = tmp_path / filename
    target.write_text(source, encoding="utf-8")
    report = scan_path(target)

    assert report.errors == []
    assert {finding.file for finding in report.findings} == {filename}
    assert len({finding.finding_id for finding in report.findings}) == len(report.findings)
    assert all(
        finding.evidence and finding.line > 0 and finding.column > 0 for finding in report.findings
    )
    assert tuple(finding.primitive for finding in report.findings if finding.algorithm == "ECDSA")
    assert all(
        finding.primitive == Primitive.SIGNATURE
        for finding in report.findings
        if finding.algorithm == "ECDSA"
    )
    assert all(
        finding.primitive == Primitive.KEY_AGREEMENT
        for finding in report.findings
        if finding.algorithm == "ECDH"
    )
    assert [
        (item.algorithm, item.operation, item.metadata.get("named_curve"))
        for item in report.findings
        if item.primitive != Primitive.PROTOCOL
    ] == ecc
    protocol_findings = [item for item in report.findings if item.primitive == Primitive.PROTOCOL]
    assert [
        (item.operation, item.metadata["configured_version"]) for item in protocol_findings
    ] == tls
    assert all(item.metadata["negotiated_version"] is None for item in protocol_findings)
    assert "private-key-canary" not in json.dumps(report.to_dict())


@pytest.fixture(scope="module")
def certificate_data() -> tuple[bytes, bytes, bytes]:
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ec_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ECDAT test")])
    start = datetime(2020, 1, 1, tzinfo=UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=1))
    )
    pem = builder.serial_number(1).public_key(ec_key.public_key()).sign(rsa_key, hashes.SHA256())
    der = builder.serial_number(2).public_key(rsa_key.public_key()).sign(ec_key, hashes.SHA384())
    private = ec_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return (
        pem.public_bytes(serialization.Encoding.PEM),
        der.public_bytes(serialization.Encoding.DER),
        private,
    )


@pytest.mark.parametrize("as_zip", [False, True])
def test_certificate_and_protocol_cbom(
    tmp_path: Path, certificate_data: tuple[bytes, bytes, bytes], as_zip: bool
) -> None:
    pem, der, private = certificate_data
    files = {
        "certs/chain.pem": pem + private + pem,
        "certs/other.cer": der,
        "certs/private.pem": private,
        "src/app.ts": _TYPESCRIPT.encode(),
    }
    if as_zip:
        target = tmp_path / "repo.zip"
        with zipfile.ZipFile(target, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
    else:
        target = tmp_path
        for name, data in files.items():
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    report = scan_path(target)
    assert report.errors == []
    certificates = [
        finding for finding in report.findings if finding.primitive == Primitive.CERTIFICATE
    ]
    assert [(finding.file, finding.line) for finding in certificates] == [
        ("certs/chain.pem", 1),
        ("certs/chain.pem", 1 + pem.count(b"\n") + private.count(b"\n")),
        ("certs/other.cer", 1),
    ]
    assert certificates[0].metadata["subject_public_key_algorithm"] == "EC"
    assert certificates[0].metadata["certificate_signature_algorithm"] == "RSA with SHA-256"
    assert certificates[0].metadata["named_curve"] == "secp256r1"
    assert certificates[2].metadata["subject_public_key_algorithm"] == "RSA"
    assert certificates[2].metadata["certificate_signature_algorithm"] == "ECDSA with SHA-384"
    assert "named_curve" not in certificates[2].metadata

    cbom = generate_cbom(target)
    components = cbom["components"]
    certificate_assets = [
        asset for asset in components if asset["cryptoProperties"]["assetType"] == "certificate"
    ]
    assert len(certificate_assets) == 2
    expected_certificate = next(
        asset
        for asset in certificate_assets
        if asset["bom-ref"].endswith(certificates[0].metadata["fingerprint_sha256"])
    )
    assert len(expected_certificate["evidence"]["occurrences"]) == 2
    properties = {item["name"]: item["value"] for item in expected_certificate["properties"]}
    assert json.loads(properties[f"ecdat:occurrence/{certificates[0].finding_id}"]) == (
        certificates[0].metadata
    )
    protocol = next(asset for asset in components if asset["name"] == "TLS")
    assert protocol["cryptoProperties"] == {
        "assetType": "protocol",
        "protocolProperties": {"type": "tls"},
    }
    versions = [
        json.loads(item["value"])
        for item in protocol["properties"]
        if item["name"].startswith("ecdat:occurrence/")
    ]
    assert {
        "setting": "minimum_version",
        "configured_version": "TLS 1.2",
        "negotiated_version": None,
    } in versions
    ecdh = next(asset for asset in components if asset["name"] == "ECDH")
    assert ecdh["cryptoProperties"]["algorithmProperties"]["primitive"] == "key-agree"
    for output in (report.to_dict(), cbom):
        payload = json.dumps(output)
        assert "BEGIN PRIVATE KEY" not in payload
        assert private.splitlines()[1].decode() not in payload


def test_reports_malformed_certificates_and_continues(
    tmp_path: Path, certificate_data: tuple[bytes, bytes, bytes]
) -> None:
    pem, _, _ = certificate_data
    (tmp_path / "bad.der").write_bytes(b"malformed-der-canary")
    (tmp_path / "mixed.pem").write_bytes(
        b"-----BEGIN CERTIFICATE-----\nmalformed-pem-canary\n-----END CERTIFICATE-----\n" + pem
    )
    report = scan_path(tmp_path)
    assert [(item.file, item.line) for item in report.findings] == [("mixed.pem", 4)]
    assert report.skipped_files == 1
    assert report.scanned_files == 1
    assert set(report.errors) == {
        "bad.der: malformed X.509 DER certificate",
        "mixed.pem: line 1: malformed X.509 PEM certificate",
    }
    assert "canary" not in json.dumps(report.to_dict())


def test_folder_certificate_reads_use_ingestion_size_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("ecdat.scanner._CERTIFICATE_LIMITS", IngestionLimits(max_file_size=8))
    (tmp_path / "oversize.der").write_bytes(b"xxxxxxxxxxxx")
    report = scan_path(tmp_path)
    assert report.findings == []
    assert report.skipped_files == 1
    assert report.errors == ["oversize.der: certificate file exceeds remaining scan size limit"]
