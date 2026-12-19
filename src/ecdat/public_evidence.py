"""Build synthetic evidence from scanner vocabulary without quoting source text."""

from dataclasses import replace

from .assessment_context import _reported_operation
from .assessment_models import Operation
from .discovery import curve_metadata
from .go_discovery import _GO_APIS
from .java_discovery import _JAVA_TYPES
from .javascript_discovery import _NODE_MODULES
from .models import REDACTED_SOURCE_EVIDENCE, STRUCTURAL_SOURCE_EVIDENCE, CryptoFinding, Primitive
from .python_discovery import _EC, _PYCRYPTO_ECC, _XDH_KEYS
from .rules import profile_for

_CERTIFICATE_FIELDS = {
    "format",
    "fingerprint_sha256",
    "subject_public_key_algorithm",
    "subject_public_key_algorithm_oid",
    "certificate_signature_algorithm",
    "certificate_signature_algorithm_oid",
    "certificate_signature_hash",
    "certificate_signature_padding",
    "certificate_signature_salt_length",
    "certificate_signature_mgf_hash",
    "certificate_ca",
    "certificate_path_length",
    "certificate_key_usage",
}
_TLS_FIELDS = {"setting", "configured_version", "negotiated_version"}
_KEY_USAGES = {
    "sign",
    "signing",
    "signature",
    "signature_generation",
    "verification",
    "key_agreement",
    "key_establishment",
    "key_transport",
    "encryption",
    "decryption",
}
_LIBRARIES = {
    "python": {
        "Crypto",
        "Cryptodome",
        "cryptography",
        "hashlib",
        "hmac",
        "ssl",
        "rsa",
        _EC,
        *_PYCRYPTO_ECC,
        *_XDH_KEYS,
    },
    "java": {f"{package}.{name}" for name, package in _JAVA_TYPES.items()},
    "go": {*_GO_APIS, "crypto/ecdh", "crypto/tls"},
    "javascript": {*_NODE_MODULES.values(), "webcrypto"},
    "typescript": {*_NODE_MODULES.values(), "webcrypto"},
    "x509": {"x509"},
}


def public_finding(finding: CryptoFinding) -> CryptoFinding:
    # These fields are emitted by scanner detectors from fixed vocabularies or
    # parsed certificate structure. Never copy arbitrary source-derived metadata.
    allowed = set()
    if finding.primitive == Primitive.CERTIFICATE:
        allowed |= _CERTIFICATE_FIELDS
    if finding.primitive == Primitive.PROTOCOL:
        allowed |= _TLS_FIELDS
    metadata = {key: value for key, value in finding.metadata.items() if key in allowed}
    curve = finding.metadata.get("named_curve")
    if isinstance(curve, str) and len(curve) <= 20:
        metadata.update(curve_metadata(curve))
    size = finding.metadata.get("key_size_bits")
    if type(size) is int and 0 < size < 2**31:
        metadata["key_size_bits"] = size
    usage = finding.metadata.get("key_usage")
    if isinstance(usage, str) and usage in _KEY_USAGES:
        metadata["key_usage"] = usage
    profile = profile_for(finding.algorithm)
    operation = _reported_operation(finding)
    evidence = REDACTED_SOURCE_EVIDENCE
    if profile and operation != Operation.UNKNOWN and finding.primitive != Primitive.CERTIFICATE:
        evidence = f"{operation.value}({profile.canonical_name}, [redacted])"
        metadata["evidence_format"] = STRUCTURAL_SOURCE_EVIDENCE
    if (
        finding.operation == "hash"
        and finding.language in {"javascript", "typescript"}
        and operation in {Operation.HASHING, Operation.AUTHENTICATION}
    ):
        metadata["source_operation"] = (
            "createHmac" if operation == Operation.AUTHENTICATION else "createHash"
        )
    library = finding.library
    if library not in _LIBRARIES.get(finding.language, ()):
        library = (
            "unresolved Python library" if finding.language == "python" else "unresolved library"
        )
    return replace(finding, evidence=evidence, metadata=metadata, library=library)
