from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass

from .assessment_models import Configuration, EvidenceRole, Operation
from .models import CryptoFinding, Primitive
from .rules import profile_for
from .scanner import _parser_for
from .syntax import named_children, node_text, string_literal


@dataclass(frozen=True, slots=True)
class AssessmentContext:
    role: EvidenceRole
    algorithm: str
    operation: Operation
    configuration: Configuration


_OPERATIONS = {
    "hash": Operation.HASHING,
    "digest": Operation.HASHING,
    "createHash": Operation.HASHING,
    "createHmac": Operation.AUTHENTICATION,
    "encrypt": Operation.ENCRYPTION,
    "decrypt": Operation.DECRYPTION,
    "sign": Operation.SIGNING,
    "verify": Operation.VERIFICATION,
    "signature": Operation.SIGNATURE,
    "key_generation": Operation.KEY_GENERATION,
    "key_agreement": Operation.KEY_AGREEMENT,
    "key_transport": Operation.KEY_AGREEMENT,
    "key_establishment": Operation.KEY_AGREEMENT,
    "key_import": Operation.KEY_IMPORT,
    "configure_curve": Operation.CONFIGURATION,
}
_RSA_PSS_NAMES = {"RSASSA-PSS", "RSA-PSS"}
_ENCRYPTION_MODES = {"CBC", "CCM", "CFB", "CTR", "ECB", "GCM", "OFB", "XTS"}
_JAVA_FACTORY = re.compile(r'(?:[\w.]+\.)?getInstance\(\s*(?:/\*.*?\*/\s*)*"([A-Za-z0-9_/-]+)"')
_GO_RSA_SIZE = re.compile(
    r"(?:\w+\.)(?:GenerateKey\(\s*[\w.]+\s*,|"
    r"GenerateMultiPrimeKey\(\s*[\w.]+\s*,\s*[\w.]+\s*,)"
    r"\s*(\d{1,10})\s*[,)]"
)
_JS_CIPHER = re.compile(r"^aes-?(128|192|256)-(cbc|ccm|cfb|ctr|ecb|gcm|ofb|xts)$", re.IGNORECASE)
_POST_QUANTUM_NAMES = re.compile(
    r"(ML-KEM)(?:-(?:512|768|1024))?|"
    r"(ML-DSA)(?:-(?:44|65|87))?|"
    r"(SLH-DSA)(?:-(?:SHA2|SHAKE)-(?:128|192|256)[SF])?"
)


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _bits(value: object) -> int | None:
    return value if type(value) is int and 0 < value <= 2**31 - 1 else None


def _digest(value: object) -> str | None:
    name = _text(value)
    if name is None:
        return None
    name = name.upper()
    if match := re.fullmatch(r"SHA-?(1|224|256|384|512)", name):
        return f"SHA-{match[1]}"
    return name


def algorithm_family(name: str) -> str:
    compact = name.upper()
    if compact in _RSA_PSS_NAMES:
        return "RSA"
    if compact in {"X25519", "X448", "XDH"}:
        return "ECDH"
    if compact in {"ED25519", "ED448", "EDDSA"}:
        return "EdDSA"
    if compact in {"EC", "ELLIPTIC CURVE"}:
        return "Elliptic Curve"
    if match := _POST_QUANTUM_NAMES.fullmatch(compact):
        return next(family for family in match.groups() if family is not None)
    profile = profile_for(name)
    return profile.canonical_name if profile else name


def _reported_operation(finding: CryptoFinding) -> Operation:
    if finding.primitive == Primitive.PROTOCOL:
        return Operation.CONFIGURATION
    if finding.operation == "hash" and finding.language in {"javascript", "typescript"}:
        method = finding.metadata.get("source_operation")
        if method == "createHash":
            return Operation.HASHING
        if method == "createHmac":
            return Operation.AUTHENTICATION
        # Old local reports lacked the scanner's structured method. A direct callee
        # prefix is sufficient here, including when the arguments were truncated.
        if match := re.match(r"^(?:[\w$]+\s*\.\s*)*(createHash|createHmac)\s*\(", finding.evidence):
            return _OPERATIONS[match[1]]
        return Operation.UNKNOWN
    if finding.operation in _OPERATIONS:
        return _OPERATIONS[finding.operation]
    if finding.primitive == Primitive.HASH and finding.operation == "construct":
        return Operation.HASHING
    if finding.primitive == Primitive.KEY_DERIVATION:
        return Operation.KEY_DERIVATION
    if finding.operation == "construct":
        if finding.library == "java.security.Signature":
            return Operation.SIGNATURE
        if finding.primitive == Primitive.SYMMETRIC or finding.library == "javax.crypto.Cipher":
            return Operation.CIPHER
    return Operation.UNKNOWN


def _python_literals(evidence: str, family: str) -> tuple[int | None, str | None]:
    try:
        call = ast.parse(evidence, mode="eval").body
    except (SyntaxError, RecursionError, ValueError):
        return None, None
    if not isinstance(call, ast.Call):
        return None, None
    if family == "RSA":
        keyword = next(
            (kw.value for kw in call.keywords if kw.arg == "key_size"),
            None,
        )
        size = keyword
        if size is None and len(call.args) >= 2 and not isinstance(call.args[0], ast.Starred):
            size = call.args[1]
        value = size.value if isinstance(size, ast.Constant) else None
        return _bits(value), None
    if family == "AES" and isinstance(call.func, ast.Attribute) and call.func.attr == "new":
        mode = (
            call.args[1]
            if len(call.args) >= 2
            else next((kw.value for kw in call.keywords if kw.arg == "mode"), None)
        )
        if (
            isinstance(mode, ast.Attribute)
            and mode.attr.startswith("MODE_")
            and ast.dump(mode.value) == ast.dump(call.func.value)
        ):
            return None, mode.attr.removeprefix("MODE_")
    return None, None


def _javascript_literals(
    evidence: str, family: str, language: str
) -> tuple[int | None, str | None]:
    if family not in {"AES", "RSA", "ChaCha20"}:
        return None, None
    root = (
        _parser_for(".ts" if language == "typescript" else ".js").parse(evidence.encode()).root_node
    )
    if root.has_error:
        return None, None
    statements = named_children(root)
    if len(statements) != 1 or statements[0].type != "expression_statement":
        return None, None
    expressions = named_children(statements[0])
    if len(expressions) != 1 or expressions[0].type != "call_expression":
        return None, None
    call = expressions[0]
    name = node_text(call.child_by_field_name("function")).rsplit(".", 1)[-1]
    arguments = named_children(call.child_by_field_name("arguments"))
    if not arguments:
        return None, None
    selector = string_literal(arguments[0])
    if family == "AES" and selector and name in {"createCipheriv", "createDecipheriv"}:
        if match := _JS_CIPHER.fullmatch(selector):
            return int(match[1]), match[2].upper()
    if family == "ChaCha20" and selector == "chacha20-poly1305":
        return None, "POLY1305"
    if (
        family == "RSA"
        and name in {"generateKeyPair", "generateKeyPairSync"}
        and selector is not None
        and selector.lower() == "rsa"
        and len(arguments) >= 2
        and arguments[1].type == "object"
    ):
        size = None
        for entry in named_children(arguments[1]):
            key = entry.child_by_field_name("key")
            if entry.type in {"spread_element", "method_definition"}:
                size = None
            if key is not None and key.type == "computed_property_name":
                size = None
            if (string_literal(key) or node_text(key)) == "modulusLength":
                value = node_text(entry.child_by_field_name("value"))
                size = _bits(int(value)) if re.fullmatch(r"[0-9]{1,10}", value) else None
            if (
                entry.type == "shorthand_property_identifier"
                and node_text(entry) == "modulusLength"
            ):
                size = None
        return size, None
    return None, None


def _source_configuration(
    finding: CryptoFinding, family: str, operation: Operation
) -> Configuration:
    metadata = finding.metadata
    key_size = _bits(metadata.get("key_size_bits"))
    key_usage = _text(metadata.get("key_usage"))
    mode = _text(metadata.get("cipher_mode"))
    padding = _text(metadata.get("padding"))
    digest = _digest(metadata.get("signature_hash"))
    inferred_size, inferred_mode = None, None
    if finding.language == "python" and family in {"RSA", "AES"}:
        inferred_size, inferred_mode = _python_literals(finding.evidence, family)
    if finding.language in {"javascript", "typescript"}:
        inferred_size, inferred_mode = _javascript_literals(
            finding.evidence, family, finding.language
        )
    if (
        finding.language == "go"
        and family == "RSA"
        and operation == Operation.KEY_GENERATION
        and (size := _GO_RSA_SIZE.match(finding.evidence))
    ):
        inferred_size = _bits(int(size[1]))
    if finding.language == "java" and (factory := _JAVA_FACTORY.match(finding.evidence)):
        literal = factory[1]
        if finding.library == "javax.crypto.Cipher":
            base, *parameters = literal.split("/")
            if family == "AES" and (
                size := re.fullmatch(r"AES_(128|192|256)", base, re.IGNORECASE)
            ):
                inferred_size = int(size[1])
            if len(parameters) == 2:
                if family != "RSA" and parameters[0].upper() in _ENCRYPTION_MODES:
                    inferred_mode = parameters[0].upper()
                padding = padding or parameters[1]
        if finding.library == "java.security.Signature" and (
            signature := re.fullmatch(r"(MD[25]|SHA[0-9-]+)with.+", literal, re.IGNORECASE)
        ):
            digest = digest or _digest(signature[1])
    if finding.library == "crypto/rsa" and re.match(
        r"(?:\w+\.)?(?:Encrypt|Decrypt)PKCS1v15", finding.evidence
    ):
        padding = padding or "PKCS1v15"
        if re.match(r"(?:\w+\.)?DecryptPKCS1v15SessionKey\s*\(", finding.evidence):
            key_usage = key_usage or "key_transport"
    if finding.library == "crypto/rsa" and re.match(
        r"(?:\w+\.)?(?:Encrypt|Decrypt)OAEP", finding.evidence
    ):
        padding = padding or "OAEP"
    return Configuration(
        key_size_bits=key_size or inferred_size,
        key_usage=key_usage,
        named_curve=_text(metadata.get("named_curve")),
        cipher_mode=mode.upper() if mode else inferred_mode,
        padding=padding,
        signature_hash=digest,
        tls_setting=(_text(metadata.get("setting")) or finding.operation)
        if family == "TLS"
        else None,
        configured_tls_version=_text(metadata.get("configured_version")),
    )


def _certificate_signature(name: str) -> tuple[str, str | None]:
    if match := re.fullmatch(r"(RSA|ECDSA|DSA) with (\S+)", name, re.IGNORECASE):
        return algorithm_family(match[1]), _digest(match[2])
    return algorithm_family(name), None


def _nonnegative_int(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _subject_operation(
    subject: str, subject_name: str, usage: tuple[str, ...] | None, ca: bool | None
) -> Operation:
    if usage is not None:
        flags = set(usage)
        signing = {"digital_signature", "content_commitment", "crl_sign"}
        if ca is True:
            signing.add("key_cert_sign")
        if flags and flags <= signing and subject != "ECDH":
            return Operation.SIGNATURE
        if "key_agreement" in flags and flags <= {
            "key_agreement",
            "encipher_only",
            "decipher_only",
        }:
            if subject in {"ECDH", "Elliptic Curve"}:
                return Operation.KEY_AGREEMENT
        return Operation.UNKNOWN
    if subject_name.upper() in _RSA_PSS_NAMES or subject in {"EdDSA", "DSA", "ECDSA"}:
        return Operation.SIGNATURE
    if subject == "ECDH":
        return Operation.KEY_AGREEMENT
    return Operation.UNKNOWN


def contexts_for(finding: CryptoFinding) -> Iterator[AssessmentContext]:
    if finding.primitive != Primitive.CERTIFICATE:
        family = algorithm_family(finding.algorithm)
        operation = _reported_operation(finding)
        yield AssessmentContext(
            EvidenceRole.SOURCE,
            family,
            operation,
            _source_configuration(finding, family, operation),
        )
        return
    metadata = finding.metadata
    subject_name = _text(metadata.get("subject_public_key_algorithm")) or "Unknown"
    subject = algorithm_family(subject_name)
    raw_usage = metadata.get("certificate_key_usage")
    usage = (
        tuple(raw_usage)
        if isinstance(raw_usage, (list, tuple)) and all(isinstance(flag, str) for flag in raw_usage)
        else None
    )
    raw_ca = metadata.get("certificate_ca")
    ca = raw_ca if type(raw_ca) is bool else None
    curve = _text(metadata.get("named_curve"))
    if curve is None and subject_name.upper() in {"X25519", "X448", "ED25519", "ED448"}:
        curve = subject_name.lower()
    yield AssessmentContext(
        EvidenceRole.CERTIFICATE_SUBJECT,
        subject,
        _subject_operation(subject, subject_name, usage, ca),
        Configuration(
            key_size_bits=_bits(metadata.get("subject_public_key_size_bits")),
            named_curve=curve,
            certificate_ca=ca,
            certificate_path_length=_nonnegative_int(metadata.get("certificate_path_length")),
            certificate_key_usage=usage,
        ),
    )
    signature = _text(metadata.get("certificate_signature_algorithm")) or "Unknown"
    family, digest = _certificate_signature(signature)
    yield AssessmentContext(
        EvidenceRole.CERTIFICATE_SIGNATURE,
        family,
        Operation.SIGNATURE,
        Configuration(
            signature_hash=_digest(metadata.get("certificate_signature_hash")) or digest,
            padding=_text(metadata.get("certificate_signature_padding")),
            signature_mgf_hash=_digest(metadata.get("certificate_signature_mgf_hash")),
            signature_salt_length=_nonnegative_int(
                metadata.get("certificate_signature_salt_length")
            ),
        ),
    )
