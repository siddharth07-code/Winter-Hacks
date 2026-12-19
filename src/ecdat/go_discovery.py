from __future__ import annotations

from collections.abc import Iterator

from tree_sitter import Node

from .discovery import Detection, curve_metadata, tls_detection
from .syntax import named_children, node_text, walk_tree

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
    "crypto/ecdsa": {
        "GenerateKey": ("ECDSA", "key_generation"),
        "Sign": ("ECDSA", "sign"),
        "SignASN1": ("ECDSA", "sign"),
        "Verify": ("ECDSA", "verify"),
        "VerifyASN1": ("ECDSA", "verify"),
    },
    "crypto/dsa": {
        "GenerateParameters": ("DSA", "key_generation"),
        "GenerateKey": ("DSA", "key_generation"),
        "Sign": ("DSA", "sign"),
        "Verify": ("DSA", "verify"),
    },
    "crypto/elliptic": {"GenerateKey": ("EC", "key_generation")},
}
_GO_CURVES = {"P224", "P256", "P384", "P521", "X25519"}
_GO_TLS_SETTINGS = {"MinVersion": "minimum_version", "MaxVersion": "maximum_version"}
_GO_TLS_VERSIONS = {f"VersionTLS1{minor}": f"TLSv1.{minor}" for minor in range(4)}
_GO_FUNCTIONS = {"function_declaration", "method_declaration", "func_literal"}


def _go_qualified_type(node: Node | None, imports: dict[str, str]) -> str:
    if node is not None and node.type == "pointer_type":
        children = named_children(node)
        node = children[0] if children else None
    if node is None or node.type != "qualified_type":
        return ""
    package = imports.get(node_text(node.child_by_field_name("package")))
    return f"{package}.{node_text(node.child_by_field_name('name'))}" if package else ""


def _go_parameter(node: Node, name: str) -> Node | None:
    parent = node.parent
    while parent is not None and parent.type not in _GO_FUNCTIONS:
        parent = parent.parent
    if parent is None:
        return None
    for field in ("parameters", "receiver"):
        for declaration in named_children(parent.child_by_field_name(field)):
            if any(
                node_text(binding) == name for binding in declaration.children_by_field_name("name")
            ):
                return declaration
    return None


def _go_member(node: Node | None, imports: dict[str, str]) -> tuple[str, str]:
    if node is None or node.type != "selector_expression":
        return "", ""
    receiver = node.child_by_field_name("operand")
    if receiver is None or receiver.type != "identifier":
        return "", ""
    name = node_text(receiver)
    package = imports.get(name, "")
    if package and _go_parameter(node, name) is not None:
        package = ""
    return package, node_text(node.child_by_field_name("field"))


def _go_curve(node: Node | None, imports: dict[str, str], curve_package: str) -> str | None:
    if node is None or node.type != "call_expression":
        return None
    package, method = _go_member(node.child_by_field_name("function"), imports)
    if package == curve_package and method in _GO_CURVES:
        return method
    return None


def _go_call(node: Node, imports: dict[str, str]) -> Detection | None:
    function = node.child_by_field_name("function")
    package, method = _go_member(function, imports)
    if detected := _GO_APIS.get(package, {}).get(method):
        algorithm, operation = detected
        metadata = {}
        if package in {"crypto/ecdsa", "crypto/elliptic"} and method == "GenerateKey":
            args = named_children(node.child_by_field_name("arguments"))
            if args:
                metadata = curve_metadata(_go_curve(args[0], imports, "crypto/elliptic"))
        return Detection(package, algorithm, operation, metadata)
    if package == "crypto/ecdh" and method in _GO_CURVES:
        parent = node.parent
        grandparent = parent.parent if parent is not None else None
        if (
            parent is not None
            and parent.type == "selector_expression"
            and parent.child_by_field_name("operand") == node
            and grandparent is not None
            and grandparent.type == "call_expression"
            and node_text(parent.child_by_field_name("field"))
            in {"GenerateKey", "NewPrivateKey", "NewPublicKey"}
        ):
            return None
        return Detection("crypto/ecdh", "ECDH", "configure_curve", curve_metadata(method))
    if function is None or function.type != "selector_expression":
        return None
    receiver = function.child_by_field_name("operand")
    method = node_text(function.child_by_field_name("field"))
    if method == "ECDH" and receiver is not None and receiver.type == "identifier":
        binding = _go_parameter(node, node_text(receiver))
        if (
            binding is not None
            and _go_qualified_type(binding.child_by_field_name("type"), imports)
            == "crypto/ecdh.PrivateKey"
        ):
            return Detection("crypto/ecdh", "ECDH", "key_agreement")
    if curve := _go_curve(receiver, imports, "crypto/ecdh"):
        if method in {"GenerateKey", "NewPrivateKey", "NewPublicKey"}:
            operation = "key_generation" if method == "GenerateKey" else "key_import"
            return Detection(
                "crypto/ecdh",
                "ECDH",
                operation,
                curve_metadata(curve),
                evidence=f"{node_text(receiver)}.{method}",
            )
    return None


def _go_tls_version(value: Node, imports: dict[str, str]) -> str | None:
    library, constant = _go_member(value, imports)
    if library == "crypto/tls":
        return _GO_TLS_VERSIONS.get(constant)
    if value.type != "int_literal":
        return None
    try:
        wire_version = int(node_text(value), 0)
    except ValueError:
        return None
    return f"TLSv1.{wire_version - 0x0301}" if 0x0301 <= wire_version <= 0x0304 else None


def _go_tls_config(node: Node, imports: dict[str, str]) -> Iterator[tuple[Node, Detection]]:
    if _go_qualified_type(node.child_by_field_name("type"), imports) != "crypto/tls.Config":
        return
    for item in named_children(node.child_by_field_name("body")):
        if item.type != "keyed_element":
            continue
        key = node_text(item.child_by_field_name("key"))
        setting = _GO_TLS_SETTINGS.get(key)
        if setting is None:
            continue
        values = named_children(item.child_by_field_name("value"))
        if len(values) != 1:
            continue
        version = _go_tls_version(values[0], imports)
        if version and (detected := tls_detection("crypto/tls", setting, version, node_text(item))):
            yield item, detected


def _go_tls_assignment(node: Node, imports: dict[str, str]) -> Iterator[tuple[Node, Detection]]:
    if not any(child.type == "=" for child in node.children):
        return
    targets = named_children(node.child_by_field_name("left"))
    values = named_children(node.child_by_field_name("right"))
    if len(targets) != len(values):
        return
    for target, value in zip(targets, values, strict=True):
        if target.type != "selector_expression":
            continue
        receiver = target.child_by_field_name("operand")
        setting = _GO_TLS_SETTINGS.get(node_text(target.child_by_field_name("field")))
        if setting is None or receiver is None or receiver.type != "identifier":
            continue
        binding = _go_parameter(node, node_text(receiver))
        if (
            binding is None
            or _go_qualified_type(binding.child_by_field_name("type"), imports)
            != "crypto/tls.Config"
        ):
            continue
        version = _go_tls_version(value, imports)
        if version and (
            detected := tls_detection(
                "crypto/tls", setting, version, f"{node_text(target)} = {node_text(value)}"
            )
        ):
            yield target, detected


def go_detections(root: Node) -> Iterator[tuple[Node, Detection]]:
    imports: dict[str, str] = {}
    for declaration in root.named_children:
        if declaration.type != "import_declaration":
            continue
        for spec in walk_tree(declaration):
            if spec.type != "import_spec" or spec.has_error:
                continue
            package = node_text(spec.child_by_field_name("path"))[1:-1]
            alias = node_text(spec.child_by_field_name("name")) or package.rsplit("/", 1)[-1]
            if package in _GO_APIS.keys() | {"crypto/ecdh", "crypto/tls"} and alias not in {
                ".",
                "_",
            }:
                imports[alias] = package

    for node in walk_tree(root):
        if node.has_error:
            continue
        if node.type == "call_expression" and (detected := _go_call(node, imports)):
            yield node, detected
        if node.type == "composite_literal":
            yield from _go_tls_config(node, imports)
        if node.type == "assignment_statement":
            yield from _go_tls_assignment(node, imports)
