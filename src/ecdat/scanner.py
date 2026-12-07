from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from .ingestion import IGNORED_DIRECTORIES, prepare_repository
from .models import CryptoFinding, ScanReport
from .rules import AlgorithmProfile, profile_for

SUPPORTED_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}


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
    clean_evidence = " ".join(evidence.strip().split())[:300]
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


def _dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return None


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
        if "ec" in dotted_parts:
            return "EC", "key_generation"
        if "dsa" in dotted_parts:
            return "DSA", "key_generation"
    return None


def scan_python(source: str, relative_file: str) -> list[CryptoFinding]:
    tree = ast.parse(source, filename=relative_file)
    findings: list[CryptoFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dotted = _dotted_name(node.func)
        if not dotted:
            continue
        detected = _python_algorithm(node, dotted)
        if not detected:
            continue
        algorithm, operation = detected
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


_JS_CALL_PATTERNS = (
    (re.compile(r"(?:createHash|createHmac)\s*\(\s*['\"]([^'\"]+)"), "hash"),
    (re.compile(r"createCipheriv\s*\(\s*['\"]([^'\"]+)"), "encrypt"),
    (re.compile(r"(?:subtle\.)?digest\s*\(\s*['\"]([^'\"]+)"), "digest"),
    (re.compile(r"generateKeyPairSync\s*\(\s*['\"]([^'\"]+)"), "key_generation"),
)


def _walk_tree(node: Node) -> Iterator[Node]:
    yield node
    for child in node.children:
        yield from _walk_tree(child)


def _parser_for(suffix: str) -> Parser:
    if suffix in {".ts", ".tsx"}:
        capsule = (
            tree_sitter_typescript.language_tsx()
            if suffix == ".tsx"
            else tree_sitter_typescript.language_typescript()
        )
    else:
        capsule = tree_sitter_javascript.language()
    return Parser(Language(capsule))


def scan_javascript(source: str, relative_file: str, suffix: str) -> list[CryptoFinding]:
    encoded = source.encode()
    tree = _parser_for(suffix).parse(encoded)
    findings: list[CryptoFinding] = []
    language = "typescript" if suffix in {".ts", ".tsx"} else "javascript"
    for node in _walk_tree(tree.root_node):
        if node.type not in {"call_expression", "new_expression"}:
            continue
        function_node = node.child_by_field_name("function")
        if function_node is not None:
            function_text = encoded[function_node.start_byte : function_node.end_byte].decode(
                errors="replace"
            )
            # Only inspect the call that directly invokes the crypto API. Parent
            # calls in fluent chains (createHash(...).update(...).digest(...))
            # contain an earlier call in their callee and would duplicate it.
            if "(" in function_text:
                continue
        expression = encoded[node.start_byte : node.end_byte].decode(errors="replace")
        for pattern, operation in _JS_CALL_PATTERNS:
            match = pattern.search(expression)
            if not match:
                continue
            algorithm = match.group(1)
            finding = _make_finding(
                relative_file=relative_file,
                line=node.start_point.row + 1,
                column=node.start_point.column + 1,
                language=language,
                library="node:crypto" if "crypto" in source else "webcrypto",
                operation=operation,
                algorithm=algorithm,
                evidence=expression,
            )
            if finding:
                findings.append(finding)
            break
    return findings


def _iter_source_files(root: Path) -> Iterator[Path]:
    candidates = [root] if root.is_file() else root.rglob("*")
    for path in candidates:
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        if any(part in IGNORED_DIRECTORIES for part in path.parts):
            continue
        yield path


def _scan_prepared_path(root: Path) -> ScanReport:
    report = ScanReport.empty(root)
    base = root.parent if root.is_file() else root
    for path in _iter_source_files(root):
        relative_file = path.relative_to(base).as_posix()
        try:
            source = path.read_text(encoding="utf-8")
            if path.suffix.lower() == ".py":
                findings = scan_python(source, relative_file)
            else:
                findings = scan_javascript(source, relative_file, path.suffix.lower())
            report.findings.extend(findings)
            report.scanned_files += 1
        except (OSError, SyntaxError, UnicodeError) as exc:
            report.errors.append(f"{relative_file}: {exc}")
            report.skipped_files += 1
    report.findings.sort(key=lambda item: (item.file, item.line, item.column, item.rule_id))
    return report


def scan_path(target: str | Path) -> ScanReport:
    source = Path(target).expanduser().resolve()
    with prepare_repository(source) as repository:
        report = _scan_prepared_path(repository.root)
    report.root = str(source)
    return report
