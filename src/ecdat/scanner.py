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

from .ingestion import IGNORED_DIRECTORIES, prepare_repository
from .models import CryptoFinding, ScanReport
from .rules import AlgorithmProfile, normalize_algorithm, profile_for

SUPPORTED_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".go"}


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
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(reversed(current.children))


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


_JAVA_APIS = {
    "MessageDigest": ("java.security", "digest"),
    "Cipher": ("javax.crypto", "construct"),
    "Signature": ("java.security", "construct"),
    "KeyPairGenerator": ("java.security", "key_generation"),
}
_JAVA_HASHES = {"MD5", "SHA1", "SHA224", "SHA256", "SHA384", "SHA512"}
_JAVA_CIPHERS = {"AES", "DES", "3DES", "RSA", "CHACHA20"}


def _node_text(node: Node | None) -> str:
    return (node.text or b"").decode() if node is not None else ""


def _java_name(node: Node | None) -> str:
    if node is None:
        return ""
    if node.type == "identifier":
        return _node_text(node)
    if node.type == "scoped_identifier":
        parent, member = "scope", "name"
    elif node.type == "field_access":
        parent, member = "object", "field"
    else:
        return ""
    qualifier = _java_name(node.child_by_field_name(parent))
    return f"{qualifier}.{_node_text(node.child_by_field_name(member))}" if qualifier else ""


def _java_algorithm(api: str, value: str) -> str | None:
    if api == "Cipher":
        parts = value.split("/")
        if len(parts) not in {1, 3} or not all(parts):
            return None
        base = parts[0]
        if base.upper() in {"AES_128", "AES_192", "AES_256"}:
            base = "AES"
        algorithm = normalize_algorithm(base)
        return algorithm if algorithm in _JAVA_CIPHERS else None
    if api == "MessageDigest":
        algorithm = normalize_algorithm(value)
        return algorithm if algorithm in _JAVA_HASHES else None
    if api == "Signature":
        direct = {"RSA": "RSA", "RSASSA-PSS": "RSA", "DSA": "DSA"}
        if value.upper() in direct:
            return direct[value.upper()]
        match = re.fullmatch(
            r"(?:NONE|MD[25]|SHA-?(?:1|224|256|384|512))WITH(RSA|DSA)", value.upper()
        )
        return match.group(1) if match else None
    if value.upper() == "RSASSA-PSS":
        return "RSA"
    algorithm = normalize_algorithm(value)
    return algorithm if algorithm in {"RSA", "DSA"} else None


def scan_java(source: str, relative_file: str) -> list[CryptoFinding]:
    root = _parser_for(".java").parse(source.encode()).root_node
    imports: dict[str, str] = {}
    wildcard_packages: set[str] = set()
    for declaration in root.named_children:
        if declaration.type != "import_declaration" or declaration.has_error:
            continue
        if any(child.type == "static" for child in declaration.children):
            continue
        parts = [child for child in declaration.named_children if not child.is_extra]
        if not parts:
            continue
        name = _java_name(parts[0])
        if parts[-1].type == "asterisk":
            wildcard_packages.add(name)
        else:
            package, _, api = name.rpartition(".")
            imports[api] = package

    findings: list[CryptoFinding] = []
    for node in _walk_tree(root):
        if node.type != "method_invocation" or node.has_error:
            continue
        if _node_text(node.child_by_field_name("name")) != "getInstance":
            continue
        receiver = _java_name(node.child_by_field_name("object"))
        qualifier, _, api = receiver.rpartition(".")
        if api not in _JAVA_APIS:
            continue
        package, operation = _JAVA_APIS[api]
        if not qualifier:
            qualifier = imports.get(api, package if package in wildcard_packages else "")
        if qualifier != package:
            continue
        arguments = node.child_by_field_name("arguments")
        if arguments is None:
            continue
        literal = next((child for child in arguments.named_children if not child.is_extra), None)
        if literal is None or literal.type != "string_literal":
            continue
        value = re.fullmatch(r'"([A-Za-z0-9_/-]+)"', _node_text(literal))
        algorithm = _java_algorithm(api, value.group(1)) if value else None
        if algorithm is None:
            continue
        finding = _make_finding(
            relative_file=relative_file,
            line=node.start_point.row + 1,
            column=node.start_point.column + 1,
            language="java",
            library=f"{package}.{api}",
            operation=operation,
            algorithm=algorithm,
            evidence=_node_text(node),
        )
        if finding:
            findings.append(finding)
    return findings


_GO_APIS = {
    "crypto/md5": {"New": ("MD5", "construct"), "Sum": ("MD5", "digest")},
    "crypto/sha1": {"New": ("SHA-1", "construct"), "Sum": ("SHA-1", "digest")},
    "crypto/sha256": {
        "New": ("SHA-256", "construct"),
        "Sum256": ("SHA-256", "digest"),
        "New224": ("SHA-224", "construct"),
        "Sum224": ("SHA-224", "digest"),
    },
    "crypto/aes": {"NewCipher": ("AES", "construct")},
    "crypto/des": {
        "NewCipher": ("DES", "construct"),
        "NewTripleDESCipher": ("3DES", "construct"),
    },
    "crypto/rsa": {
        "GenerateKey": ("RSA", "key_generation"),
        "GenerateMultiPrimeKey": ("RSA", "key_generation"),
        "EncryptOAEP": ("RSA", "encrypt"),
        "EncryptPKCS1v15": ("RSA", "encrypt"),
        "DecryptOAEP": ("RSA", "decrypt"),
        "DecryptPKCS1v15": ("RSA", "decrypt"),
        "DecryptPKCS1v15SessionKey": ("RSA", "decrypt"),
        "SignPKCS1v15": ("RSA", "sign"),
        "SignPSS": ("RSA", "sign"),
        "VerifyPKCS1v15": ("RSA", "verify"),
        "VerifyPSS": ("RSA", "verify"),
    },
}


def scan_go(source: str, relative_file: str) -> list[CryptoFinding]:
    root = _parser_for(".go").parse(source.encode()).root_node
    imports: dict[str, str] = {}
    for declaration in root.named_children:
        if declaration.type != "import_declaration":
            continue
        for spec in _walk_tree(declaration):
            if spec.type != "import_spec" or spec.has_error:
                continue
            package = _node_text(spec.child_by_field_name("path"))[1:-1]
            alias = _node_text(spec.child_by_field_name("name")) or package.rsplit("/", 1)[-1]
            if package in _GO_APIS and alias not in {".", "_"}:
                imports[alias] = package

    findings: list[CryptoFinding] = []
    for node in _walk_tree(root):
        if node.type != "call_expression" or node.has_error:
            continue
        function = node.child_by_field_name("function")
        if function is None or function.type != "selector_expression":
            continue
        receiver = function.child_by_field_name("operand")
        if receiver is None or receiver.type != "identifier":
            continue
        package = imports.get(_node_text(receiver))
        if package is None:
            continue
        detected = _GO_APIS[package].get(_node_text(function.child_by_field_name("field")))
        if detected is None:
            continue
        algorithm, operation = detected
        finding = _make_finding(
            relative_file=relative_file,
            line=node.start_point.row + 1,
            column=node.start_point.column + 1,
            language="go",
            library=package,
            operation=operation,
            algorithm=algorithm,
            evidence=_node_text(node),
        )
        if finding:
            findings.append(finding)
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
            suffix = path.suffix.lower()
            if suffix == ".py":
                findings = scan_python(source, relative_file)
            elif suffix == ".java":
                findings = scan_java(source, relative_file)
            elif suffix == ".go":
                findings = scan_go(source, relative_file)
            else:
                findings = scan_javascript(source, relative_file, suffix)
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
