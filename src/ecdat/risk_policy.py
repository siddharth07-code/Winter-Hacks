from __future__ import annotations

from .assessment_context import AssessmentContext
from .assessment_models import (
    AssessmentConfidence,
    ClassicalAssessment,
    ClassicalRisk,
    ConfidenceLevel,
    EvidenceRole,
    MigrationPriority,
    Operation,
    QuantumAssessment,
    QuantumExposure,
    RiskRating,
    UrgencyLevel,
)
from .discovery import curve_metadata

POLICY_VERSION = "1.0"
CLASSICAL_PUBLIC_KEY = {"RSA", "Elliptic Curve", "ECDSA", "ECDH", "DSA", "EdDSA"}
POST_QUANTUM = {"ML-KEM", "ML-DSA", "SLH-DSA"}
_MODERN_HASHES = {"SHA-224", "SHA-256", "SHA-384", "SHA-512", "SHA3-256"}
_KDFS = {"PBKDF2", "scrypt"}
_CURVES_AT_STRENGTH_FLOOR = {
    "secp224r1",
    "secp256r1",
    "secp384r1",
    "secp521r1",
    "x25519",
    "x448",
}
_SMALL_CURVES = {
    "secp160k1",
    "secp160r1",
    "secp160r2",
    "secp192k1",
    "secp192r1",
    "sect163k1",
    "sect163r1",
    "sect163r2",
    "sect193r1",
    "sect193r2",
}
_CLASSICAL_POINTS = {
    ClassicalRisk.UNKNOWN: 0,
    ClassicalRisk.INFORMATIONAL: 0,
    ClassicalRisk.LOW: 10,
    ClassicalRisk.MEDIUM: 40,
    ClassicalRisk.HIGH: 65,
    ClassicalRisk.CRITICAL: 85,
}
_UNKNOWN_CONFIGURATION = RiskRating(
    ClassicalRisk.UNKNOWN, "The finding does not establish the parameters needed for this check."
)
_NO_CONFIGURATION_RULE = RiskRating(
    ClassicalRisk.INFORMATIONAL, "This policy has no separate configuration check for this use."
)


def _algorithm_risk(ctx: AssessmentContext) -> RiskRating:
    algorithm = ctx.algorithm
    if algorithm in {"MD5", "SHA-1"}:
        if ctx.operation == Operation.AUTHENTICATION:
            return RiskRating(
                ClassicalRisk.MEDIUM,
                "The legacy digest warrants migration. Its collision attacks do not directly "
                "demonstrate a break of a keyed HMAC.",
            )
        return RiskRating(
            ClassicalRisk.CRITICAL if algorithm == "MD5" else ClassicalRisk.HIGH,
            f"{algorithm} has practical collision attacks. Consequences depend on how the "
            "digest is used.",
        )
    if algorithm == "DES":
        return RiskRating(ClassicalRisk.CRITICAL, "DES has a 56-bit key and is obsolete.")
    if algorithm == "3DES":
        return RiskRating(
            ClassicalRisk.HIGH,
            "TDEA/3DES is retired for applying new cryptographic protection.",
        )
    if algorithm == "DSA":
        level = (
            ClassicalRisk.MEDIUM if ctx.operation == Operation.VERIFICATION else ClassicalRisk.HIGH
        )
        return RiskRating(level, "FIPS 186-5 retains DSA only for legacy signature verification.")
    if algorithm in CLASSICAL_PUBLIC_KEY:
        return RiskRating(
            ClassicalRisk.LOW,
            f"{algorithm} can provide classical security with suitable parameters and protocols.",
        )
    if algorithm in {"AES", "ChaCha20"}:
        return RiskRating(
            ClassicalRisk.LOW,
            f"{algorithm} is a modern primitive. Security depends on the mode or construction "
            "and how its keys and nonces are managed.",
        )
    if algorithm in _MODERN_HASHES | _KDFS | POST_QUANTUM:
        return RiskRating(
            ClassicalRisk.LOW, "The primitive is not classically deprecated by this policy."
        )
    if algorithm == "TLS":
        return RiskRating(
            ClassicalRisk.INFORMATIONAL,
            "Assess TLS through the available version settings and protocol configuration.",
        )
    return RiskRating(ClassicalRisk.UNKNOWN, "No classical risk rule covers this algorithm.")


def _tls_risk(ctx: AssessmentContext) -> RiskRating:
    version = ctx.configuration.configured_tls_version
    if version in {"TLS 1.0", "TLS 1.1"}:
        return RiskRating(
            ClassicalRisk.HIGH,
            f"The source explicitly configures deprecated {version}. Negotiation is unknown.",
        )
    if version == "TLS 1.2" and ctx.configuration.tls_setting == "maximum_version":
        return RiskRating(
            ClassicalRisk.MEDIUM, "A TLS 1.2 ceiling prevents use of TLS 1.3 in this setting."
        )
    if version in {"TLS 1.2", "TLS 1.3"}:
        return RiskRating(
            ClassicalRisk.LOW,
            f"The source configures {version}. Effective versions, suites and peer behavior "
            "require deployment verification.",
        )
    return _UNKNOWN_CONFIGURATION


def _symmetric_risk(ctx: AssessmentContext) -> RiskRating:
    config = ctx.configuration
    if ctx.algorithm == "AES" and config.key_size_bits not in {None, 128, 192, 256}:
        return RiskRating(
            ClassicalRisk.HIGH, "The indicated AES key size is outside the FIPS 197 key sizes."
        )
    if config.cipher_mode == "ECB":
        return RiskRating(ClassicalRisk.HIGH, "ECB can reveal repeated plaintext blocks.")
    if config.cipher_mode in {"CBC", "CTR", "OFB", "CFB"}:
        return RiskRating(
            ClassicalRisk.MEDIUM,
            f"{config.cipher_mode} alone does not authenticate ciphertext; surrounding "
            "authentication could not be established.",
        )
    if config.cipher_mode in {"GCM", "CCM", "POLY1305"}:
        size_note = (
            f"The indicated key size is {config.key_size_bits} bits. "
            if config.key_size_bits
            else ""
        )
        return RiskRating(
            ClassicalRisk.LOW,
            f"{size_note}The source indicates an authenticated construction. Confirm "
            "nonce uniqueness, appropriate tags, and key management.",
        )
    return _UNKNOWN_CONFIGURATION


def insecure_rsa_key_size(algorithm: str, size: int | None) -> bool:
    return algorithm == "RSA" and size is not None and size < 2048


def _public_key_risk(ctx: AssessmentContext) -> RiskRating:
    config = ctx.configuration
    ratings: list[RiskRating] = []
    if config.signature_hash in {"MD2", "MD5", "SHA-1"}:
        level = (
            ClassicalRisk.CRITICAL
            if config.signature_hash in {"MD2", "MD5"}
            else ClassicalRisk.HIGH
        )
        ratings.append(RiskRating(level, f"The signature uses deprecated {config.signature_hash}."))
    if ctx.algorithm == "RSA":
        if config.key_size_bits is not None and insecure_rsa_key_size(
            ctx.algorithm, config.key_size_bits
        ):
            level = ClassicalRisk.CRITICAL if config.key_size_bits < 1024 else ClassicalRisk.HIGH
            ratings.append(
                RiskRating(
                    level,
                    f"The explicit {config.key_size_bits}-bit RSA key is below the 2048-bit "
                    "floor for new protection in this policy.",
                )
            )
        elif config.key_size_bits is not None:
            ratings.append(
                RiskRating(
                    ClassicalRisk.LOW,
                    f"The explicit {config.key_size_bits}-bit RSA key meets the size floor. "
                    "Confirm padding and protocol safety separately.",
                )
            )
        padding = (config.padding or "").upper()
        if ctx.operation in {Operation.ENCRYPTION, Operation.DECRYPTION, Operation.CIPHER} and (
            padding in {"PKCS1V15", "PKCS1PADDING", "NOPADDING"}
        ):
            ratings.append(
                RiskRating(
                    ClassicalRisk.HIGH if padding == "NOPADDING" else ClassicalRisk.MEDIUM,
                    f"Explicit {config.padding} warrants review of the RSA ciphertext scheme "
                    "and its error handling before further use.",
                )
            )
    if ctx.algorithm in {"ECDSA", "ECDH", "Elliptic Curve"} and config.named_curve:
        curve = curve_metadata(config.named_curve).get("named_curve")
        if curve in _SMALL_CURVES:
            ratings.append(
                RiskRating(
                    ClassicalRisk.HIGH,
                    f"The explicit {config.named_curve} curve falls below this policy's "
                    "112-bit classical strength floor.",
                )
            )
        if curve in _CURVES_AT_STRENGTH_FLOOR:
            ratings.append(
                RiskRating(
                    ClassicalRisk.LOW,
                    f"The explicit {config.named_curve} curve meets the classical size floor. "
                    "Confirm suitability for the specific operation and protocol.",
                )
            )
    if not ratings:
        return _UNKNOWN_CONFIGURATION
    highest = max(ratings, key=lambda rating: _CLASSICAL_POINTS[rating.level])
    return RiskRating(highest.level, " ".join(rating.rationale for rating in ratings))


def assess_classical(ctx: AssessmentContext) -> ClassicalAssessment:
    if ctx.algorithm == "TLS":
        configuration = _tls_risk(ctx)
    elif ctx.algorithm in {"AES", "ChaCha20"}:
        configuration = _symmetric_risk(ctx)
    elif ctx.algorithm in CLASSICAL_PUBLIC_KEY:
        configuration = _public_key_risk(ctx)
    elif ctx.algorithm in _KDFS:
        configuration = _UNKNOWN_CONFIGURATION
    else:
        configuration = _NO_CONFIGURATION_RULE
    return ClassicalAssessment(_algorithm_risk(ctx), configuration)


def assess_quantum(ctx: AssessmentContext) -> QuantumAssessment:
    if ctx.algorithm in CLASSICAL_PUBLIC_KEY:
        return QuantumAssessment(
            QuantumExposure.SUSCEPTIBLE,
            "A sufficiently capable fault-tolerant quantum computer could attack the "
            "factoring or discrete-logarithm assumption.",
        )
    if ctx.algorithm in POST_QUANTUM:
        return QuantumAssessment(
            QuantumExposure.POST_QUANTUM_DESIGN,
            "This is a standardized post-quantum algorithm family. Implementation and "
            "parameter selection remain separate checks.",
        )
    if ctx.algorithm in _MODERN_HASHES | {"MD5", "SHA-1", "AES", "ChaCha20", "DES", "3DES"}:
        size = ctx.configuration.key_size_bits
        note = f" The source indicates a {size}-bit key." if size else ""
        return QuantumAssessment(
            QuantumExposure.REDUCED_MARGIN,
            "Generic quantum attacks can reduce security margins, depending on the "
            "security property and parameters." + note,
        )
    return QuantumAssessment(
        QuantumExposure.UNKNOWN, "Quantum resistance is unresolved from the available evidence."
    )


def migration_priority(
    ctx: AssessmentContext, classical: ClassicalAssessment, quantum: QuantumAssessment
) -> MigrationPriority:
    classical_points = max(
        _CLASSICAL_POINTS[classical.algorithm.level],
        _CLASSICAL_POINTS[classical.configuration.level],
    )
    quantum_points = 25 if quantum.exposure == QuantumExposure.SUSCEPTIBLE else 0
    operation_points = 0
    if ctx.role == EvidenceRole.SOURCE and (classical_points >= 40 or quantum_points):
        if ctx.operation in {Operation.ENCRYPTION, Operation.SIGNING, Operation.KEY_AGREEMENT}:
            operation_points = 10
        elif ctx.operation == Operation.KEY_GENERATION:
            operation_points = 5
    score = min(100, classical_points + quantum_points + operation_points)
    if score >= 85:
        level = UrgencyLevel.IMMEDIATE
    elif score >= 60:
        level = UrgencyLevel.HIGH
    elif score >= 25:
        level = UrgencyLevel.PLANNED
    else:
        level = UrgencyLevel.MONITOR
    return MigrationPriority(level, score, classical_points, quantum_points, operation_points)


def assessment_confidence(
    ctx: AssessmentContext,
    classical: ClassicalAssessment,
    finding_confidence: float,
    recommendation_review: bool,
) -> AssessmentConfidence:
    reasons: list[str] = []
    low = finding_confidence < 0.70 or classical.algorithm.level == ClassicalRisk.UNKNOWN
    if finding_confidence < 0.90:
        reasons.append("The scanner reported limited confidence in the finding.")
    if classical.algorithm.level == ClassicalRisk.UNKNOWN:
        reasons.append("No policy rule covers the observed algorithm.")
    if classical.configuration.level == ClassicalRisk.UNKNOWN:
        reasons.append("Relevant parameter values are missing or outside this policy's coverage.")
    if ctx.role == EvidenceRole.CERTIFICATE_SIGNATURE and ctx.algorithm in CLASSICAL_PUBLIC_KEY:
        reasons.append(
            "Issuer key parameters are unavailable without verified issuer key evidence."
        )
    elif ctx.algorithm in {"RSA", "AES"} and ctx.configuration.key_size_bits is None:
        reasons.append("The key size is unknown.")
    if ctx.operation in {Operation.UNKNOWN, Operation.CIPHER} or (
        ctx.operation == Operation.SIGNATURE and ctx.role == EvidenceRole.SOURCE
    ):
        reasons.append("The exact operation or direction is unresolved.")
    if (
        ctx.role == EvidenceRole.CERTIFICATE_SUBJECT
        and ctx.configuration.certificate_key_usage is not None
    ):
        reasons.append(
            "Certificate KeyUsage describes permitted use. Deployed use has not been established."
        )
    if (
        ctx.role != EvidenceRole.CERTIFICATE_SIGNATURE
        and ctx.operation in {Operation.KEY_GENERATION, Operation.KEY_IMPORT, Operation.UNKNOWN}
        and ctx.algorithm in {"RSA", "Elliptic Curve"}
    ):
        reasons.append("Determine the intended key purpose before selecting a replacement.")
        low = True
    if ctx.algorithm == "TLS":
        reasons.append("Static TLS settings do not establish deployed behavior or negotiation.")
    if low:
        level = ConfidenceLevel.LOW
    elif reasons:
        level = ConfidenceLevel.MEDIUM
    else:
        level = ConfidenceLevel.HIGH
    if recommendation_review:
        reasons.append("The recommended change requires application or interoperability review.")
    return AssessmentConfidence(level, finding_confidence, bool(reasons), tuple(reasons))
