from __future__ import annotations

import re

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import PublicKeyAlgorithmOID, SignatureAlgorithmOID

from .discovery import Detection, curve_metadata

CERTIFICATE_SUFFIXES = {".pem", ".crt", ".cer", ".cert", ".der"}
_PEM_BOUNDARY = re.compile(rb"^-----(BEGIN|END) CERTIFICATE-----[ \t]*\r?$", re.MULTILINE)
_PUBLIC_KEY_NAMES = {
    PublicKeyAlgorithmOID.RSAES_PKCS1_v1_5: "RSA",
    PublicKeyAlgorithmOID.RSASSA_PSS: "RSASSA-PSS",
    PublicKeyAlgorithmOID.EC_PUBLIC_KEY: "EC",
    PublicKeyAlgorithmOID.DSA: "DSA",
    PublicKeyAlgorithmOID.ED25519: "Ed25519",
    PublicKeyAlgorithmOID.ED448: "Ed448",
    PublicKeyAlgorithmOID.X25519: "X25519",
    PublicKeyAlgorithmOID.X448: "X448",
}
_SIGNATURE_NAMES = {}
for _name, _oid in vars(SignatureAlgorithmOID).items():
    _family, _, _digest = _name.partition("_WITH_")
    if _family in {"RSA", "ECDSA", "DSA"} and _digest:
        if _digest.startswith("SHA") and not _digest.startswith("SHA3_"):
            _digest = _digest.replace("SHA", "SHA-", 1)
        _SIGNATURE_NAMES[_oid] = f"{_family} with {_digest.replace('_', '-')}"
_SIGNATURE_NAMES.update(
    {
        SignatureAlgorithmOID.RSASSA_PSS: "RSASSA-PSS",
        SignatureAlgorithmOID.ED25519: "Ed25519",
        SignatureAlgorithmOID.ED448: "Ed448",
    }
)
_KEY_USAGES = (
    "digital_signature",
    "content_commitment",
    "key_encipherment",
    "data_encipherment",
    "key_agreement",
    "key_cert_sign",
    "crl_sign",
)


def _subject_usage(certificate: x509.Certificate, metadata: dict[str, object]) -> None:
    try:
        extensions = certificate.extensions
    except (ValueError, x509.DuplicateExtension, x509.UnsupportedGeneralNameType):
        return
    for extension in extensions:
        if isinstance(extension.value, x509.BasicConstraints):
            metadata["certificate_ca"] = extension.value.ca
            if extension.value.path_length is not None:
                metadata["certificate_path_length"] = extension.value.path_length
        elif isinstance(extension.value, x509.KeyUsage):
            usage = extension.value
            flags = [name for name in _KEY_USAGES if getattr(usage, name)]
            if usage.key_agreement:
                flags += [
                    name for name in ("encipher_only", "decipher_only") if getattr(usage, name)
                ]
            metadata["certificate_key_usage"] = flags


def _signature_parameters(certificate: x509.Certificate, metadata: dict[str, object]) -> None:
    try:
        signature_hash = certificate.signature_hash_algorithm
    except (UnsupportedAlgorithm, ValueError):
        signature_hash = None
    if signature_hash is not None:
        metadata["certificate_signature_hash"] = signature_hash.name
    if certificate.signature_algorithm_oid != SignatureAlgorithmOID.RSASSA_PSS:
        return
    metadata["certificate_signature_padding"] = "PSS"
    try:
        parameters = certificate.signature_algorithm_parameters
    except (UnsupportedAlgorithm, ValueError):
        return
    if not isinstance(parameters, padding.PSS):
        return
    # cryptography 51 has no public accessor for the decoded salt length or MGF1 digest.
    salt = getattr(parameters, "_salt_length", None)
    if type(salt) is int and salt >= 0:
        metadata["certificate_signature_salt_length"] = salt
    mgf = parameters.mgf
    digest = getattr(mgf, "_algorithm", None) if isinstance(mgf, padding.MGF1) else None
    if isinstance(digest, hashes.HashAlgorithm):
        metadata["certificate_signature_mgf_hash"] = digest.name


def _certificate_detection(
    certificate: x509.Certificate, encoding: str, *, include_key_sizes: bool
) -> Detection:
    key_oid = certificate.public_key_algorithm_oid
    signature_oid = certificate.signature_algorithm_oid
    metadata: dict[str, object] = {
        "format": encoding,
        "fingerprint_sha256": certificate.fingerprint(hashes.SHA256()).hex(),
        "subject_public_key_algorithm": _PUBLIC_KEY_NAMES.get(key_oid, key_oid.dotted_string),
        "subject_public_key_algorithm_oid": key_oid.dotted_string,
        "certificate_signature_algorithm": _SIGNATURE_NAMES.get(
            signature_oid, signature_oid.dotted_string
        ),
        "certificate_signature_algorithm_oid": signature_oid.dotted_string,
    }
    _signature_parameters(certificate, metadata)
    _subject_usage(certificate, metadata)
    if key_oid == PublicKeyAlgorithmOID.EC_PUBLIC_KEY or (
        include_key_sizes
        and key_oid in {PublicKeyAlgorithmOID.RSAES_PKCS1_v1_5, PublicKeyAlgorithmOID.RSASSA_PSS}
    ):
        try:
            public_key = certificate.public_key()
        except (UnsupportedAlgorithm, ValueError):
            public_key = None
        if isinstance(public_key, ec.EllipticCurvePublicKey):
            metadata.update(curve_metadata(public_key.curve.name))
        if include_key_sizes and isinstance(
            public_key, (ec.EllipticCurvePublicKey, rsa.RSAPublicKey)
        ):
            metadata["subject_public_key_size_bits"] = public_key.key_size
    return Detection("x509", "X509", "certificate", metadata, f"X.509 {encoding} certificate")


def certificate_detections(
    data: bytes, suffix: str, *, include_key_sizes: bool = False
) -> tuple[list[tuple[int, Detection]], list[str]]:
    detections: list[tuple[int, Detection]] = []
    errors: list[str] = []
    start: int | None = None
    line = 1
    start_line = 1
    previous = 0
    has_pem_boundary = False
    for marker in _PEM_BOUNDARY.finditer(data):
        has_pem_boundary = True
        line += data.count(b"\n", previous, marker.start())
        previous = marker.start()
        if marker[1] == b"BEGIN":
            if start is not None:
                errors.append(f"line {start_line}: unterminated X.509 PEM block")
            start, start_line = marker.start(), line
        elif start is None:
            errors.append(f"line {line}: unmatched X.509 PEM end marker")
        else:
            try:
                cert = x509.load_pem_x509_certificate(data[start : marker.end()])
                detections.append(
                    (
                        start_line,
                        _certificate_detection(cert, "PEM", include_key_sizes=include_key_sizes),
                    )
                )
            except (ValueError, UnsupportedAlgorithm):
                errors.append(f"line {start_line}: malformed X.509 PEM certificate")
            start = None
    if start is not None:
        errors.append(f"line {start_line}: unterminated X.509 PEM block")
    if has_pem_boundary:
        return detections, errors
    if b"-----BEGIN CERTIFICATE-----" in data:
        return [], ["malformed X.509 PEM certificate marker"]
    if b"-----BEGIN " in data:
        return [], []
    if suffix == ".pem":
        return [], ["missing X.509 PEM certificate marker"]
    try:
        cert = x509.load_der_x509_certificate(data)
        return [(1, _certificate_detection(cert, "DER", include_key_sizes=include_key_sizes))], []
    except (ValueError, UnsupportedAlgorithm):
        return [], ["malformed X.509 DER certificate"]
