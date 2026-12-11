from __future__ import annotations

from .assessment_context import AssessmentContext
from .assessment_models import (
    ClassicalAssessment,
    ClassicalRisk,
    EvidenceRole,
    Operation,
    Recommendation,
    StandardReference,
)
from .risk_policy import CLASSICAL_PUBLIC_KEY, POST_QUANTUM, insecure_rsa_key_size


def _nist(identifier: str, path: str) -> StandardReference:
    return StandardReference(identifier, f"https://csrc.nist.gov/pubs/{path}/final")


_ML_KEM = _nist("FIPS 203", "fips/203")
_ML_DSA = _nist("FIPS 204", "fips/204")
_SLH_DSA = _nist("FIPS 205", "fips/205")
_AES = _nist("FIPS 197", "fips/197")
_SHA2 = _nist("FIPS 180-4", "fips/180-4/upd1")
_SHA3 = _nist("FIPS 202", "fips/202")
_DSS = _nist("FIPS 186-5", "fips/186-5")
_GCM = _nist("SP 800-38D", "sp/800/38/d")
_KEM_GUIDANCE = _nist("SP 800-227", "sp/800/227")
_TLS_GUIDANCE = _nist("SP 800-52 Rev. 2", "sp/800/52/r2")
_TRANSITION = _nist("SP 800-131A Rev. 2", "sp/800/131/a/r2")
_KEY_MANAGEMENT = _nist("SP 800-57 Part 1 Rev. 5", "sp/800/57/pt1/r5")
_MD5 = StandardReference("RFC 6151", "https://www.rfc-editor.org/rfc/rfc6151")
_TLS_LEGACY = StandardReference("RFC 8996", "https://www.rfc-editor.org/rfc/rfc8996")


def _signature(ctx: AssessmentContext) -> Recommendation:
    prerequisites = (
        "Validate support in signer, verifier, key storage and wire or artifact formats.",
        "Select parameters and test signature sizes, performance, and interoperability.",
    )
    if ctx.role == EvidenceRole.CERTIFICATE_SIGNATURE:
        action = "Plan certificate and chain migration with the issuer."
        prerequisites += (
            "Verify CA issuance, trust-store and certificate path support before reissuance.",
        )
    elif ctx.role == EvidenceRole.CERTIFICATE_SUBJECT:
        action = "Plan rotation of the certificate's subject signing key."
        prerequisites += (
            "Verify support for the replacement subject key, then arrange certificate reissuance.",
        )
    elif ctx.operation == Operation.VERIFICATION:
        action = "Add post-quantum verification for newly issued signatures."
        prerequisites += (
            "Define an explicit legacy verification window for existing signatures and keys.",
        )
    else:
        action = "Plan signing keys and signatures for a post-quantum signature scheme."
        prerequisites += ("Deploy compatible verification before switching signers.",)
    return Recommendation(
        action,
        ("ML-DSA", "SLH-DSA"),
        "ML-DSA is a lattice-based signature option. SLH-DSA offers a hash-based "
        "alternative when its signature size and performance suit the application.",
        prerequisites,
        (_ML_DSA, _SLH_DSA, _DSS),
        human_review=True,
    )


def _key_establishment(ctx: AssessmentContext) -> Recommendation:
    prerequisites = (
        "Confirm peer, library, wire-format and policy support before choosing parameters.",
        "If transitioning with both classical and post-quantum secrets, use a reviewed "
        "protocol profile with a defined combiner and downgrade protection.",
    )
    if ctx.operation == Operation.DECRYPTION:
        prerequisites += ("Plan compatibility for previously transported keys and ciphertext.",)
    return Recommendation(
        "Evaluate an authenticated key-establishment protocol that supports ML-KEM.",
        ("ML-KEM in a vetted protocol profile",),
        "ML-KEM establishes a shared secret. The surrounding protocol provides peer "
        "authentication, key derivation, and data protection.",
        prerequisites,
        (_ML_KEM, _KEM_GUIDANCE),
        human_review=True,
    )


def _rsa_envelope(ctx: AssessmentContext) -> Recommendation:
    action = (
        "Plan legacy decryption and migrate ciphertext to a reviewed hybrid encryption envelope."
        if ctx.operation == Operation.DECRYPTION
        else "Inventory the RSA cipher's purpose and design a compatible encryption envelope."
    )
    return Recommendation(
        action,
        ("Reviewed ML-KEM + KDF + AEAD envelope",),
        "For payload encryption, encapsulate a shared secret with ML-KEM, derive an encryption "
        "key using the protocol KDF, and protect the payload with AEAD. This requires a new "
        "protocol and ciphertext format.",
        (
            "Determine whether the current RSA call protects payloads or transports keys.",
            "Authenticate recipient public keys and use a vetted envelope with nonce management "
            "and authenticated context binding.",
            "Version ciphertext formats and plan legacy decryption, key rotation, and rollback.",
        ),
        (_ML_KEM, _KEM_GUIDANCE, _GCM),
        human_review=True,
    )


def _deprecated_hash(ctx: AssessmentContext) -> Recommendation:
    authentication = ctx.operation == Operation.AUTHENTICATION
    alternatives = ("HMAC-SHA-256",) if authentication else ("SHA-256", "SHA3-256")
    references = (_SHA2, _TRANSITION, _MD5) if authentication else (_SHA2, _SHA3, _TRANSITION, _MD5)
    return Recommendation(
        "Replace the legacy MAC." if authentication else "Replace the legacy security digest.",
        alternatives,
        "An updated digest removes reliance on MD5 or SHA-1. The application purpose determines "
        "whether a digest, MAC, signature, or password-specific KDF is appropriate.",
        (
            "Confirm the purpose and update both producers and consumers of the digest or MAC.",
            "Version stored values and plan verification or recomputation of legacy values.",
        ),
        references,
        human_review=True,
    )


def _symmetric(ctx: AssessmentContext) -> Recommendation:
    if ctx.operation == Operation.DECRYPTION:
        action = "Re-encrypt legacy ciphertext using authenticated encryption."
    else:
        action = (
            "Use authenticated encryption for payloads that require confidentiality and integrity."
        )
    return Recommendation(
        action,
        ("AES-GCM",),
        "AES-GCM provides confidentiality and integrity when its key, nonce, and tag "
        "requirements are met.",
        (
            "Confirm the use case and compatibility of existing ciphertext formats.",
            "Guarantee nonce uniqueness per key and verify tags before using plaintext.",
            "Plan key rotation and data migration.",
        ),
        (_AES, _GCM, _TRANSITION),
        human_review=True,
    )


def _tls(ctx: AssessmentContext, risk: ClassicalRisk) -> Recommendation:
    action = "Verify effective TLS policy across endpoints and peers."
    alternatives: tuple[str, ...] = ()
    if risk in {ClassicalRisk.HIGH, ClassicalRisk.MEDIUM}:
        action = "Update the explicit TLS policy and verify deployment compatibility."
        alternatives = ("TLS 1.3",)
    return Recommendation(
        action,
        alternatives,
        "Source settings describe policy inputs. Actual negotiation and post-quantum "
        "key establishment depend on both peers and deployed configuration.",
        (
            f"Check the effect of the {ctx.configuration.tls_setting or 'observed'} setting, "
            "including overrides, supported clients and endpoint defaults.",
            "Verify enabled and negotiated versions in an authorized deployment test and "
            "check key-establishment and authentication separately.",
        ),
        (_TLS_GUIDANCE, _TLS_LEGACY),
        human_review=True,
    )


def recommendations_for(
    ctx: AssessmentContext, classical: ClassicalAssessment
) -> tuple[Recommendation, ...]:
    algorithm, operation = ctx.algorithm, ctx.operation
    risk = classical.configuration.level
    if algorithm in {"MD5", "SHA-1"}:
        return (_deprecated_hash(ctx),)
    if algorithm in {"DES", "3DES"} or (
        algorithm in {"AES", "ChaCha20"} and risk in {ClassicalRisk.HIGH, ClassicalRisk.MEDIUM}
    ):
        return (_symmetric(ctx),)
    if algorithm == "TLS":
        return (_tls(ctx, risk),)
    if algorithm in CLASSICAL_PUBLIC_KEY:
        if (
            ctx.role == EvidenceRole.CERTIFICATE_SIGNATURE
            or operation in {Operation.SIGNING, Operation.VERIFICATION, Operation.SIGNATURE}
            or (
                algorithm in {"ECDSA", "EdDSA", "DSA"}
                and operation in {Operation.KEY_GENERATION, Operation.KEY_IMPORT}
            )
        ):
            primary = _signature(ctx)
        elif (
            operation == Operation.KEY_AGREEMENT
            or (
                algorithm == "ECDH"
                and operation in {Operation.KEY_GENERATION, Operation.KEY_IMPORT}
            )
            or (
                algorithm == "RSA"
                and ctx.configuration.key_usage == "key_transport"
                and operation in {Operation.ENCRYPTION, Operation.DECRYPTION, Operation.CIPHER}
            )
        ):
            primary = _key_establishment(ctx)
        elif algorithm == "RSA" and operation in {
            Operation.ENCRYPTION,
            Operation.DECRYPTION,
            Operation.CIPHER,
        }:
            primary = _rsa_envelope(ctx)
        else:
            primary = Recommendation(
                "Identify the key's consumers and cryptographic purpose.",
                (),
                "Replacement depends on whether the key is used for signatures, key "
                "establishment, or legacy encryption. A key declaration alone leaves that open.",
                ("Trace callers, key usages, peer support, and required legacy compatibility.",),
                (_KEY_MANAGEMENT,),
                human_review=True,
            )
        if risk in {ClassicalRisk.HIGH, ClassicalRisk.CRITICAL}:
            if ctx.role == EvidenceRole.CERTIFICATE_SUBJECT and insecure_rsa_key_size(
                algorithm, ctx.configuration.key_size_bits
            ):
                return (
                    Recommendation(
                        "Rotate or retire the undersized certificate subject key.",
                        (),
                        classical.configuration.rationale,
                        (
                            "Confirm key ownership and permitted uses. Coordinate a replacement "
                            "certificate and relying-party rollout.",
                        ),
                        (_TRANSITION, _KEY_MANAGEMENT),
                        human_review=True,
                    ),
                    primary,
                )
            return (
                Recommendation(
                    "Address the classical configuration risk alongside the quantum transition.",
                    (),
                    classical.configuration.rationale,
                    (
                        "Confirm the affected purpose and parameters, then schedule key rotation, "
                        "reissuance or retirement as applicable.",
                    ),
                    (_TRANSITION, _KEY_MANAGEMENT, _DSS),
                    human_review=True,
                ),
                primary,
            )
        return (primary,)
    if classical.algorithm.level == ClassicalRisk.UNKNOWN or risk == ClassicalRisk.UNKNOWN:
        return (
            Recommendation(
                "Collect the missing cryptographic context for review.",
                (),
                "Algorithm or configuration evidence is insufficient for a specific substitution.",
                ("Confirm the implementation, settings, and security purpose.",),
                (_KEY_MANAGEMENT,),
                human_review=True,
            ),
        )
    if algorithm in POST_QUANTUM:
        reference = {"ML-KEM": _ML_KEM, "ML-DSA": _ML_DSA, "SLH-DSA": _SLH_DSA}[algorithm]
        return (
            Recommendation(
                "Verify the selected post-quantum parameters and protocol profile.",
                (),
                "The standardized primitive depends on correct implementation and integration.",
                ("Check the parameter set, library support and interoperability.",),
                (reference,),
            ),
        )
    return ()
