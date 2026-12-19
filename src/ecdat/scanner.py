from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from .certificates import CERTIFICATE_SUFFIXES, certificate_detections
from .discovery import Detection
from .go_discovery import go_detections
from .ingestion import IGNORED_DIRECTORIES, IngestionLimits, prepare_repository
from .java_discovery import java_detections
from .javascript_discovery import (
    _WEBCRYPTO,
    _receiver,
    javascript_detections,
    javascript_imports,
)
from .models import CryptoFinding, ScanReport
from .python_discovery import PythonDiscovery, dotted_name
from .rules import AlgorithmProfile, normalize_algorithm, profile_for
from .syntax import named_children, node_text, string_literal, walk_tree

SUPPORTED_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".go"}
_NEW_ASSETS = {"EC", "ECDH", "ECDSA", "TLS", "X509"}
_PRIVATE_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*")
_CERTIFICATE_LIMITS = IngestionLimits()


def _finding_id(file: str, line: int, column: int, rule_id: str, evidence: str) -> str:
    payload = f"{file}:{line}:{column}:{rule_id}:{evidence}".encode()
    return "ecdat-" + hashlib.sha256(payload).hexdigest()[:16]


def _make_finding(
    *,
    relative_file: str,
    line: int,
    column: int,
    language: str,
    library: str,
    operation: str,
    algorithm: str,
    evidence: str,
    metadata: dict[str, object] | None = None,
) -> CryptoFinding | None:
    profile: AlgorithmProfile | None = profile_for(algorithm)
    if profile is None:
        return None
    clean_evidence = " ".join(_PRIVATE_PEM.sub("[private key omitted]", evidence).split())[:300]
    return CryptoFinding(
        schema_version="1.0",
        finding_id=_finding_id(relative_file, line, column, profile.rule_id, clean_evidence),
        file=relative_file,
        line=line,
        column=column,
        language=language,
        library=library,
        operation=operation,
        primitive=profile.primitive,
        algorithm=profile.canonical_name,
        risk=profile.risk,
        quantum_vulnerable=profile.quantum_vulnerable,
        confidence=0.95,
        evidence=clean_evidence,
        rule_id=profile.rule_id,
        metadata=metadata or {},
    )


def _syntax_finding(
    node: Node, relative_file: str, language: str, detection: Detection
) -> CryptoFinding | None:
    return _make_finding(
        relative_file=relative_file,
        line=node.start_point.row + 1,
        column=node.start_point.column + 1,
        language=language,
        library=detection.library,
        operation=detection.operation,
        algorithm=detection.algorithm,
        evidence=detection.evidence if detection.evidence is not None else node_text(node),
        metadata=detection.metadata,
    )


def _literal_string(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _python_algorithm(call: ast.Call, dotted: str) -> tuple[str, str] | None:
    leaf = dotted.rsplit(".", 1)[-1]
    leaf_upper = leaf.upper()
    if leaf_upper in {
        "MD5",
        "SHA1",
        "SHA224",
        "SHA256",
        "SHA384",
        "SHA512",
        "DES",
        "AES",
        "CHACHA20",
        "PBKDF2HMAC",
        "SCRYPT",
    }:
        return leaf, "construct"
    if leaf in {"createHash", "createHmac"} and call.args:
        value = _literal_string(call.args[0])
        return (value, leaf) if value else None
    path_parts = dotted.upper().split(".")
    if (
        leaf == "new"
        and len(path_parts) >= 2
        and path_parts[-2]
        in {
            "AES",
            "DES",
            "CHACHA20",
        }
    ):
        return path_parts[-2], "construct"
    if leaf in {"generate_private_key", "generatePrivateKey"}:
        dotted_parts = dotted.lower().split(".")
        if "rsa" in dotted_parts:
            return "RSA", "key_generation"
        if "dsa" in dotted_parts:
            return "DSA", "key_generation"
    return None


def scan_python(source: str, relative_file: str) -> list[CryptoFinding]:
    tree = ast.parse(source, filename=relative_file)
    findings: list[CryptoFinding] = []
    discovery = PythonDiscovery()
    discovery.visit(tree)
    for node, detection in discovery.detections:
        finding = _make_finding(
            relative_file=relative_file,
            line=node.lineno,
            column=node.col_offset + 1,
            language="python",
            library=detection.library,
            operation=detection.operation,
            algorithm=detection.algorithm,
            evidence=detection.evidence
            or ast.get_source_segment(source, node)
            or detection.algorithm,
            metadata=detection.metadata,
        )
        if finding:
            findings.append(finding)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dotted = dotted_name(node.func)
        if not dotted:
            continue
        detected = _python_algorithm(node, dotted)
        if not detected:
            continue
        algorithm, operation = detected
        if normalize_algorithm(algorithm) in _NEW_ASSETS:
            continue
        evidence = ast.get_source_segment(source, node) or dotted
        finding = _make_finding(
            relative_file=relative_file,
            line=node.lineno,
            column=node.col_offset + 1,
            language="python",
            library=dotted.split(".", 1)[0],
            operation=operation,
            algorithm=algorithm,
            evidence=evidence,
        )
        if finding:
            findings.append(finding)
    return findings


_JS_CALL_OPERATIONS = {
    "createHash": "hash",
    "createHmac": "hash",
    "createCipheriv": "encrypt",
    "digest": "digest",
    "generateKeyPairSync": "key_generation",
}


def _parser_for(suffix: str) -> Parser:
    if suffix in {".ts", ".tsx"}:
        capsule = (
            tree_sitter_typescript.language_tsx()
            if suffix == ".tsx"
            else tree_sitter_typescript.language_typescript()
        )
    elif suffix == ".java":
        capsule = tree_sitter_java.language()
    elif suffix == ".go":
        capsule = tree_sitter_go.language()
    else:
        capsule = tree_sitter_javascript.language()
    return Parser(Language(capsule))


def scan_javascript(source: str, relative_file: str, suffix: str) -> list[CryptoFinding]:
    root = _parser_for(suffix).parse(source.encode()).root_node
    imports = javascript_imports(root)
    findings: list[CryptoFinding] = []
    language = "typescript" if suffix in {".ts", ".tsx"} else "javascript"
    for node in walk_tree(root):
        if node.type not in {"call_expression", "new_expression"} or node.has_error:
            continue
        for detected in javascript_detections(node, imports):
            if finding := _syntax_finding(node, relative_file, language, detected):
                findings.append(finding)
        callee = node.child_by_field_name(
            "function" if node.type == "call_expression" else "constructor"
        )
        if callee is None:
            continue
        resolved_lib, _, resolved_method = _receiver(callee, imports).rpartition(".")
        if callee.type == "identifier":
            binding = imports.get(node_text(callee))
            if resolved_method in {
                "createHash",
                "createHmac",
                "createCipheriv",
                "generateKeyPairSync",
            }:
                if binding is not None and resolved_lib != "node:crypto":
                    continue
                library = "node:crypto"
                function = resolved_method
            else:
                continue
        elif resolved_method in {
            "createHash",
            "createHmac",
            "createCipheriv",
            "generateKeyPairSync",
        }:
            if resolved_lib != "node:crypto":
                continue
            library = "node:crypto"
            function = resolved_method
        elif resolved_method == "digest":
            if resolved_lib not in _WEBCRYPTO and resolved_lib != "node:crypto.webcrypto.subtle":
                continue
            library = "webcrypto"
            function = resolved_method
        else:
            continue
        operation = _JS_CALL_OPERATIONS.get(function)
        if operation is None:
            continue
        args = named_children(node.child_by_field_name("arguments"))
        algorithm = string_literal(args[0]) if args else None
        if algorithm and normalize_algorithm(algorithm) not in _NEW_ASSETS:
            metadata = {"source_operation": function} if operation == "hash" else {}
            detected = Detection(library, algorithm, operation, metadata)
            if finding := _syntax_finding(node, relative_file, language, detected):
                findings.append(finding)
    return findings


def _scan_tree_language(source: str, relative_file: str, suffix: str) -> list[CryptoFinding]:
    root = _parser_for(suffix).parse(source.encode()).root_node
    detections, language = (java_detections, "java") if suffix == ".java" else (go_detections, "go")
    findings: list[CryptoFinding] = []
    for node, detection in detections(root):
        if finding := _syntax_finding(node, relative_file, language, detection):
            findings.append(finding)
    return findings


def scan_java(source: str, relative_file: str) -> list[CryptoFinding]:
    return _scan_tree_language(source, relative_file, ".java")


def scan_go(source: str, relative_file: str) -> list[CryptoFinding]:
    return _scan_tree_language(source, relative_file, ".go")


def scan_source(source: str, relative_file: str, suffix: str) -> list[CryptoFinding]:
    if suffix == ".py":
        return scan_python(source, relative_file)
    if suffix == ".java":
        return scan_java(source, relative_file)
    if suffix == ".go":
        return scan_go(source, relative_file)
    return scan_javascript(source, relative_file, suffix)


def scan_certificates(
    data: bytes, relative_file: str, suffix: str, *, include_key_sizes: bool = False
) -> tuple[list[CryptoFinding], list[str]]:
    certificates, errors = certificate_detections(data, suffix, include_key_sizes=include_key_sizes)
    findings = []
    for line, detected in certificates:
        finding = _make_finding(
            relative_file=relative_file,
            line=line,
            column=1,
            language="x509",
            library=detected.library,
            operation=detected.operation,
            algorithm=detected.algorithm,
            evidence=detected.evidence or "",
            metadata=detected.metadata,
        )
        if finding:
            findings.append(finding)
    return findings, errors


def _iter_scan_files(root: Path) -> Iterator[Path]:
    candidates = [root] if root.is_file() else root.rglob("*")
    for path in candidates:
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES and suffix not in CERTIFICATE_SUFFIXES:
            continue
        if suffix in CERTIFICATE_SUFFIXES and path.is_symlink():
            continue
        if not path.is_file():
            continue
        if any(part in IGNORED_DIRECTORIES for part in path.parts):
            continue
        yield path


def _scan_prepared_path(root: Path, *, include_certificate_key_sizes: bool) -> ScanReport:
    report = ScanReport.empty(root)
    base = root.parent if root.is_file() else root
    certificate_bytes_left = _CERTIFICATE_LIMITS.max_total_size
    certificate_files_left = _CERTIFICATE_LIMITS.max_files
    certificate_limit_reported = False
    for path in _iter_scan_files(root):
        relative_file = path.relative_to(base).as_posix()
        try:
            suffix = path.suffix.lower()
            if suffix in CERTIFICATE_SUFFIXES:
                if certificate_files_left <= 0 or certificate_bytes_left <= 0:
                    report.skipped_files += 1
                    if not certificate_limit_reported:
                        report.errors.append(f"{relative_file}: certificate scan budget exhausted")
                        certificate_limit_reported = True
                    continue
                certificate_files_left -= 1
                limit = min(_CERTIFICATE_LIMITS.max_file_size, certificate_bytes_left)
                with path.open("rb") as certificate_file:
                    data = certificate_file.read(limit + 1)
                certificate_bytes_left -= len(data)
                if len(data) > limit:
                    raise OSError("certificate file exceeds remaining scan size limit")
                certificates, errors = scan_certificates(
                    data, relative_file, suffix, include_key_sizes=include_certificate_key_sizes
                )
                report.findings.extend(certificates)
                report.errors.extend(f"{relative_file}: {error}" for error in errors)
                if errors and not certificates:
                    report.skipped_files += 1
                else:
                    report.scanned_files += 1
                continue
            source = path.read_text(encoding="utf-8")
            report.findings.extend(scan_source(source, relative_file, suffix))
            report.scanned_files += 1
        except (OSError, RecursionError, SyntaxError, UnicodeError) as exc:
            report.errors.append(f"{relative_file}: {exc}")
            report.skipped_files += 1
    report.findings.sort(key=lambda item: (item.file, item.line, item.column, item.rule_id))
    return report


def scan_path(target: str | Path, *, include_certificate_key_sizes: bool = False) -> ScanReport:
    source = Path(target).expanduser().resolve()
    with prepare_repository(source) as repository:
        report = _scan_prepared_path(
            repository.root, include_certificate_key_sizes=include_certificate_key_sizes
        )
    report.root = str(source)
    return report
