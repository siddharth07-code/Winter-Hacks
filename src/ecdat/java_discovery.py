from __future__ import annotations

import re
from collections.abc import Iterator

from tree_sitter import Node

from .discovery import Detection, curve_metadata, tls_detection
from .rules import normalize_algorithm
from .syntax import named_children, node_text, string_literal, walk_tree

_JAVA_APIS = {
    "MessageDigest": ("java.security", "digest"),
    "Cipher": ("javax.crypto", "construct"),
    "Signature": ("java.security", "construct"),
    "KeyPairGenerator": ("java.security", "key_generation"),
    "KeyAgreement": ("javax.crypto", "key_agreement"),
    "SecretKeyFactory": ("javax.crypto", "key_derivation"),
    "SSLContext": ("javax.net.ssl", "protocol_version"),
}
_JAVA_TYPES = {api: package for api, (package, _) in _JAVA_APIS.items()}
_JAVA_TYPES.update(
    {
        "ECGenParameterSpec": "java.security.spec",
        "SSLParameters": "javax.net.ssl",
        "SSLSocket": "javax.net.ssl",
        "SSLServerSocket": "javax.net.ssl",
        "SSLEngine": "javax.net.ssl",
    }
)
_JAVA_HASHES = {"MD5", "SHA1", "SHA224", "SHA256", "SHA384", "SHA512"}
_JAVA_CIPHERS = {"AES", "DES", "3DES", "RSA", "CHACHA20"}
_JAVA_TLS_SETTERS = {
    "SSLParameters": "setProtocols",
    "SSLSocket": "setEnabledProtocols",
    "SSLServerSocket": "setEnabledProtocols",
    "SSLEngine": "setEnabledProtocols",
}


def _java_name(node: Node | None) -> str:
    if node is None:
        return ""
    if node.type in {"identifier", "type_identifier"}:
        return node_text(node)
    if node.type == "scoped_identifier":
        parent, member = "scope", "name"
    elif node.type == "field_access":
        parent, member = "object", "field"
    elif node.type == "scoped_type_identifier":
        children = named_children(node)
        return ".".join(_java_name(child) for child in children)
    else:
        return ""
    qualifier = _java_name(node.child_by_field_name(parent))
    return f"{qualifier}.{node_text(node.child_by_field_name(member))}" if qualifier else ""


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
        direct = {"RSA": "RSA", "RSASSA-PSS": "RSA", "DSA": "DSA", "ECDSA": "ECDSA"}
        if value.upper() in direct:
            return direct[value.upper()]
        match = re.fullmatch(
            r"(?:NONE|MD[25]|SHA-?(?:1|224|256|384|512)|SHA3-(?:224|256|384|512))"
            r"WITH(RSA|DSA|ECDSA)(?:INP1363FORMAT)?",
            value.upper(),
        )
        return match.group(1) if match else None
    if api == "KeyAgreement":
        return "ECDH" if value.upper() in {"ECDH", "XDH", "X25519", "X448"} else None
    if api == "SecretKeyFactory":
        if re.fullmatch(r"PBKDF2WITHHMAC(?:SHA-?(?:1|224|256|384|512))", value.upper()):
            return "PBKDF2"
        return None
    if value.upper() == "RSASSA-PSS":
        return "RSA"
    algorithm = normalize_algorithm(value)
    return algorithm if algorithm in {"RSA", "DSA", "EC"} else None


def _java_api(name: str, imports: dict[str, str], wildcard_packages: set[str]) -> str | None:
    qualifier, _, api = name.rpartition(".")
    package = _JAVA_TYPES.get(api)
    if package is None:
        return None
    if not qualifier:
        qualifier = imports.get(api, package if package in wildcard_packages else "")
    return api if qualifier == package else None


def _java_receiver_type(receiver: Node, call: Node) -> str:
    if receiver.type == "object_creation_expression":
        return _java_name(receiver.child_by_field_name("type"))
    if receiver.type != "identifier":
        return ""
    name = node_text(receiver)
    scope = call.parent
    while scope is not None:
        if scope.type in {"block", "class_body"}:
            for statement in reversed(scope.named_children):
                if statement.type not in {"local_variable_declaration", "field_declaration"}:
                    continue
                if scope.type == "block" and statement.end_byte > call.start_byte:
                    continue
                for declaration in statement.children_by_field_name("declarator"):
                    if node_text(declaration.child_by_field_name("name")) == name:
                        known_type = _java_name(statement.child_by_field_name("type"))
                        initial = declaration.child_by_field_name("value")
                        if (
                            known_type == "var"
                            and initial
                            and initial.type == "object_creation_expression"
                        ):
                            return _java_name(initial.child_by_field_name("type"))
                        return known_type
        parameters = scope.child_by_field_name("parameters")
        for parameter in named_children(parameters):
            if node_text(parameter.child_by_field_name("name")) == name:
                return _java_name(parameter.child_by_field_name("type"))
        scope = scope.parent
    return ""


def _java_detections(
    node: Node, imports: dict[str, str], wildcard_packages: set[str]
) -> Iterator[tuple[Node, Detection]]:
    args = named_children(node.child_by_field_name("arguments"))
    if not args:
        return
    first = args[0]
    value = string_literal(first)
    if node.type == "object_creation_expression":
        receiver = _java_name(node.child_by_field_name("type"))
        if value and _java_api(receiver, imports, wildcard_packages) == "ECGenParameterSpec":
            if metadata := curve_metadata(value):
                yield (
                    node,
                    Detection(
                        "java.security.spec.ECGenParameterSpec", "EC", "configure_curve", metadata
                    ),
                )
        return

    receiver_node = node.child_by_field_name("object")
    if receiver_node is None:
        return
    method = node_text(node.child_by_field_name("name"))
    if (
        method in {"setProtocols", "setEnabledProtocols"}
        and first.type == "array_creation_expression"
    ):
        receiver_type = _java_receiver_type(receiver_node, node)
        api = _java_api(receiver_type, imports, wildcard_packages)
        if api is not None and _JAVA_TLS_SETTERS.get(api) == method:
            for literal in named_children(first.child_by_field_name("value")):
                if (version := string_literal(literal)) and (
                    detected := tls_detection(
                        f"javax.net.ssl.{api}", "enabled_protocol", version, node_text(literal)
                    )
                ):
                    yield literal, detected
    if method != "getInstance" or value is None:
        return
    api = _java_api(_java_name(receiver_node), imports, wildcard_packages)
    if api not in _JAVA_APIS:
        return
    package, operation = _JAVA_APIS[api]
    library = f"{package}.{api}"
    if api == "SSLContext":
        if re.fullmatch(r"TLSv1(?:\.[0-3])?", value) and (
            detected := tls_detection(library, operation, value, node_text(node))
        ):
            yield node, detected
    elif algorithm := _java_algorithm(api, value):
        metadata = curve_metadata(value) if algorithm == "ECDH" else {}
        if algorithm == "ECDSA":
            operation = "signature"
        yield node, Detection(library, algorithm, operation, metadata)


def java_detections(root: Node) -> Iterator[tuple[Node, Detection]]:
    imports: dict[str, str] = {}
    wildcard_packages: set[str] = set()
    for declaration in root.named_children:
        if declaration.type != "import_declaration" or declaration.has_error:
            continue
        if any(child.type == "static" for child in declaration.children):
            continue
        parts = named_children(declaration)
        if not parts:
            continue
        name = _java_name(parts[0])
        if parts[-1].type == "asterisk":
            wildcard_packages.add(name)
        else:
            package, _, api = name.rpartition(".")
            imports[api] = package

    for node in walk_tree(root):
        if node.type not in {"method_invocation", "object_creation_expression"} or node.has_error:
            continue
        yield from _java_detections(node, imports, wildcard_packages)
