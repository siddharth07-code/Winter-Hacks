from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Primitive, RiskLevel

_AES_MODE = re.compile(r"AES(?:128|192|256)?(?:ECB|CBC|CTR|CFB|OFB|GCM|CCM)")
_TDES_MODE = re.compile(r"DES(?:EDE3?|3)(?:ECB|CBC|CTR|CFB|OFB)?")
_DES_MODE = re.compile(r"DES(?:ECB|CBC|CTR|CFB|OFB)")


@dataclass(frozen=True, slots=True)
class AlgorithmProfile:
    canonical_name: str
    primitive: Primitive
    risk: RiskLevel
    quantum_vulnerable: bool
    rule_id: str


_PROFILES: dict[str, AlgorithmProfile] = {
    "MD5": AlgorithmProfile("MD5", Primitive.HASH, RiskLevel.CRITICAL, False, "HASH-MD5"),
    "SHA1": AlgorithmProfile("SHA-1", Primitive.HASH, RiskLevel.HIGH, False, "HASH-SHA1"),
    "SHA224": AlgorithmProfile("SHA-224", Primitive.HASH, RiskLevel.LOW, False, "HASH-SHA224"),
    "SHA256": AlgorithmProfile("SHA-256", Primitive.HASH, RiskLevel.LOW, False, "HASH-SHA256"),
    "SHA384": AlgorithmProfile("SHA-384", Primitive.HASH, RiskLevel.LOW, False, "HASH-SHA384"),
    "SHA512": AlgorithmProfile("SHA-512", Primitive.HASH, RiskLevel.LOW, False, "HASH-SHA512"),
    "DES": AlgorithmProfile("DES", Primitive.SYMMETRIC, RiskLevel.CRITICAL, False, "SYM-DES"),
    "3DES": AlgorithmProfile("3DES", Primitive.SYMMETRIC, RiskLevel.HIGH, False, "SYM-3DES"),
    "AES": AlgorithmProfile("AES", Primitive.SYMMETRIC, RiskLevel.LOW, False, "SYM-AES"),
    "CHACHA20": AlgorithmProfile(
        "ChaCha20", Primitive.SYMMETRIC, RiskLevel.LOW, False, "SYM-CHACHA20"
    ),
    "RSA": AlgorithmProfile("RSA", Primitive.ASYMMETRIC, RiskLevel.HIGH, True, "ASYM-RSA"),
    "EC": AlgorithmProfile("Elliptic Curve", Primitive.ASYMMETRIC, RiskLevel.HIGH, True, "ASYM-EC"),
    "ECDSA": AlgorithmProfile("ECDSA", Primitive.SIGNATURE, RiskLevel.HIGH, True, "SIG-ECDSA"),
    "ECDH": AlgorithmProfile("ECDH", Primitive.KEY_AGREEMENT, RiskLevel.HIGH, True, "KA-ECDH"),
    "TLS": AlgorithmProfile("TLS", Primitive.PROTOCOL, RiskLevel.INFORMATIONAL, False, "PROTO-TLS"),
    "X509": AlgorithmProfile(
        "X.509", Primitive.CERTIFICATE, RiskLevel.INFORMATIONAL, False, "CERT-X509"
    ),
    "DSA": AlgorithmProfile("DSA", Primitive.SIGNATURE, RiskLevel.HIGH, True, "SIG-DSA"),
    "PBKDF2": AlgorithmProfile(
        "PBKDF2", Primitive.KEY_DERIVATION, RiskLevel.MEDIUM, False, "KDF-PBKDF2"
    ),
    "SCRYPT": AlgorithmProfile(
        "scrypt", Primitive.KEY_DERIVATION, RiskLevel.LOW, False, "KDF-SCRYPT"
    ),
}


def normalize_algorithm(value: str) -> str | None:
    compact = value.upper().replace("-", "").replace("_", "").replace(" ", "")
    aliases = {
        "SHA": "SHA1",
        "SHA1": "SHA1",
        "SHA224": "SHA224",
        "SHA256": "SHA256",
        "SHA384": "SHA384",
        "SHA512": "SHA512",
        "MD5": "MD5",
        "DES": "DES",
        "DESEDE": "3DES",
        "TRIPLEDES": "3DES",
        "3DES": "3DES",
        "AES": "AES",
        "AES128CBC": "AES",
        "AES192CBC": "AES",
        "AES256CBC": "AES",
        "AES128GCM": "AES",
        "AES192GCM": "AES",
        "AES256GCM": "AES",
        "CHACHA20": "CHACHA20",
        "CHACHA20POLY1305": "CHACHA20",
        "RSA": "RSA",
        "ECDSA": "ECDSA",
        "ECDH": "ECDH",
        "EC": "EC",
        "TLS": "TLS",
        "X509": "X509",
        "DSA": "DSA",
        "PBKDF2": "PBKDF2",
        "PBKDF2HMAC": "PBKDF2",
        "SCRYPT": "SCRYPT",
    }
    if compact in aliases:
        return aliases[compact]
    if _AES_MODE.fullmatch(compact):
        return "AES"
    if _TDES_MODE.fullmatch(compact):
        return "3DES"
    if _DES_MODE.fullmatch(compact):
        return "DES"
    return None


def profile_for(value: str) -> AlgorithmProfile | None:
    normalized = normalize_algorithm(value)
    return _PROFILES.get(normalized) if normalized else None
