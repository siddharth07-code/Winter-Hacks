from __future__ import annotations

import re
from collections.abc import Iterator

from tree_sitter import Node

from .discovery import Detection, curve_metadata, tls_detection
from .syntax import named_children, node_text, string_literal

_NODE_MODULES = {"crypto": "node:crypto", "tls": "node:tls", "https": "node:https"}
_WEBCRYPTO = {"crypto.subtle", "window.crypto.subtle", "globalThis.crypto.subtle"}
_TLS_METHODS = {
    "node:tls": {"createSecureContext", "createServer", "connect"},
    "node:https": {"Agent", "createServer", "get", "request"},
}
_TLS_OPTIONS = {
    "minVersion": "minimum_version",
    "maxVersion": "maximum_version",
    "secureProtocol": "protocol_version",
}


def _require_source(node: Node | None) -> str | None:
    if node is not None and node.type == "call_expression":
        args = named_children(node.child_by_field_name("arguments"))
        if node_text(node.child_by_field_name("function")) == "require" and len(args) == 1:
            return string_literal(args[0])
    return None


def _module(source: str) -> str:
    if source in _NODE_MODULES.values():
        return source
    return _NODE_MODULES.get(source, "<other>")


def javascript_imports(root: Node) -> dict[str, str]:
    imports: dict[str, str] = {}
    for statement in root.named_children:
        if statement.type == "import_statement":
            source = string_literal(statement.child_by_field_name("source"))
            clause = next(
                (
                    child
                    for child in statement.named_children
                    if child.type in {"import_clause", "import_require_clause"}
                ),
                None,
            )
            if clause is not None and clause.type == "import_require_clause":
                source = string_literal(clause.child_by_field_name("source"))
            if source is None or clause is None:
                continue
            module = _module(source)
            for child in clause.named_children:
                if child.type == "identifier":
                    imports[node_text(child)] = module
                elif child.type == "namespace_import":
                    imports[node_text(child.named_children[-1])] = module
                elif child.type == "named_imports":
                    for spec in child.named_children:
                        if spec.type != "import_specifier":
                            continue
                        name = node_text(spec.child_by_field_name("name"))
                        alias = node_text(spec.child_by_field_name("alias")) or name
                        imports[alias] = f"{module}.{name}"
        if statement.type not in {"lexical_declaration", "variable_declaration"}:
            continue
        for declarator in statement.named_children:
            if declarator.type != "variable_declarator":
                continue
            binding = declarator.child_by_field_name("name")
            source = _require_source(declarator.child_by_field_name("value"))
            module = _module(source) if source is not None else ""
            if binding is None:
                continue
            if binding.type == "identifier":
                imports[node_text(binding)] = module or "<local>"
            elif binding.type == "object_pattern":
                for item in binding.named_children:
                    if item.type == "pair_pattern":
                        name = node_text(item.child_by_field_name("key"))
                        target = item.child_by_field_name("value")
                        if target is None or target.type != "identifier":
                            continue
                        alias = node_text(target)
                    elif item.type == "shorthand_property_identifier_pattern":
                        alias = name = node_text(item)
                    else:
                        continue
                    imports[alias] = f"{module}.{name}" if module else "<local>"
    return imports


def _receiver(node: Node | None, imports: dict[str, str]) -> str:
    if node is None:
        return ""
    if node.type == "identifier":
        name = node_text(node)
        return imports.get(name, name)
    if node.type == "member_expression":
        parent = _receiver(node.child_by_field_name("object"), imports)
        member = node_text(node.child_by_field_name("property"))
        return f"{parent}.{member}" if parent else ""
    if (source := _require_source(node)) is not None:
        return _module(source)
    return ""


def _options(node: Node) -> dict[str, Node]:
    pairs: dict[str, Node] = {}
    if node.type == "object":
        for child in named_children(node):
            if child.type == "spread_element":
                pairs.clear()
            if child.type == "pair":
                key = child.child_by_field_name("key")
                if key is not None and key.type in {"property_identifier", "string"}:
                    name = string_literal(key) if key.type == "string" else node_text(key)
                    if name:
                        pairs[name] = child
            if child.type == "shorthand_property_identifier":
                pairs.pop(node_text(child), None)
    return pairs


def _option(options: dict[str, Node], name: str) -> str | None:
    pair = options.get(name)
    return string_literal(pair.child_by_field_name("value")) if pair is not None else None


def javascript_detections(node: Node, imports: dict[str, str]) -> Iterator[Detection]:
    function = node.child_by_field_name(
        "function" if node.type == "call_expression" else "constructor"
    )
    library, _, method = _receiver(function, imports).rpartition(".")
    args = named_children(node.child_by_field_name("arguments"))
    if not args:
        return
    if method in _TLS_METHODS.get(library, ()):
        if argument := next((arg for arg in args if arg.type == "object"), None):
            options = _options(argument)
            for name, setting in _TLS_OPTIONS.items():
                pattern = (
                    r"TLSv1(?:_[0-3])?_method" if name == "secureProtocol" else r"TLSv1(?:\.[0-3])?"
                )
                if (
                    (version := _option(options, name))
                    and re.fullmatch(pattern, version)
                    and (
                        detection := tls_detection(
                            library, setting, version, node_text(options[name])
                        )
                    )
                ):
                    yield detection
    if library == "node:crypto":
        if method == "createECDH":
            yield Detection(
                library, "ECDH", "key_agreement", curve_metadata(string_literal(args[0]))
            )
        if method in {"generateKeyPair", "generateKeyPairSync"} and string_literal(args[0]) == "ec":
            curve = _option(_options(args[1]), "namedCurve") if len(args) > 1 else None
            metadata = curve_metadata(curve)
            evidence = f'{method}("ec"'
            if metadata:
                evidence += f", {{namedCurve: {curve!r}}}"
            yield Detection(library, "EC", "key_generation", metadata, f"{evidence})")
        if method in {"generateKeyPair", "generateKeyPairSync"}:
            key_type = string_literal(args[0])
            if key_type in {"x25519", "x448"}:
                yield Detection(
                    library, "ECDH", "key_generation", curve_metadata(key_type), key_type
                )
    if library not in _WEBCRYPTO and library != "node:crypto.webcrypto.subtle":
        return
    options = _options(args[0])
    algorithm = (_option(options, "name") or string_literal(args[0]) or "").upper()
    if method == "generateKey" and algorithm in {"ECDSA", "ECDH", "X25519", "X448"}:
        curve = algorithm if algorithm in {"X25519", "X448"} else _option(options, "namedCurve")
        metadata = curve_metadata(curve)
        yield Detection(
            "webcrypto",
            "ECDSA" if algorithm == "ECDSA" else "ECDH",
            "key_generation",
            metadata,
            f"{algorithm} with namedCurve {curve}" if metadata else algorithm,
        )
    if method in {"sign", "verify"} and algorithm == "ECDSA":
        yield Detection("webcrypto", algorithm, method, evidence=algorithm)
    if method in {"deriveBits", "deriveKey"} and algorithm in {"ECDH", "X25519", "X448"}:
        yield Detection("webcrypto", "ECDH", "key_agreement", curve_metadata(algorithm), algorithm)
    if algorithm in {"RSASSA-PKCS1-V1_5", "RSA-PSS"}:
        if method == "generateKey":
            metadata = _webcrypto_rsa_metadata(options)
            yield Detection("webcrypto", "RSA", "key_generation", metadata, algorithm)
        elif method in {"sign", "verify"}:
            yield Detection("webcrypto", "RSA", method, evidence=algorithm)
    if algorithm == "RSA-OAEP":
        if method == "generateKey":
            metadata = _webcrypto_rsa_metadata(options)
            yield Detection("webcrypto", "RSA", "key_generation", metadata, algorithm)
        elif method in {"encrypt", "decrypt", "wrapKey", "unwrapKey"}:
            yield Detection("webcrypto", "RSA", method, evidence=algorithm)


def _webcrypto_rsa_metadata(options: dict[str, Node]) -> dict[str, object]:
    pair = options.get("modulusLength")
    value_node = pair.child_by_field_name("value") if pair is not None else None
    if value_node is not None and value_node.type == "number":
        raw = node_text(value_node)
        if raw.isdigit() and 0 < int(raw) < 2**16:
            return {"key_size_bits": int(raw)}
    return {}
