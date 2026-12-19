from __future__ import annotations

import ast

from .discovery import Detection, curve_metadata, tls_detection
from .rules import normalize_algorithm

_EC = "cryptography.hazmat.primitives.asymmetric.ec"
_HASHLIB_HASHES = {"MD5", "SHA1", "SHA224", "SHA256", "SHA384", "SHA512"}
_TRIPLE_DES_ALGORITHMS = {
    "cryptography.hazmat.primitives.ciphers.algorithms.TripleDES",
    "cryptography.hazmat.decrepit.ciphers.algorithms.TripleDES",
}
_PYCRYPTO_ECC = {"Crypto.PublicKey.ECC", "Cryptodome.PublicKey.ECC"}
_XDH_KEYS = {
    f"cryptography.hazmat.primitives.asymmetric.{curve}.{curve.upper()}PrivateKey": curve
    for curve in ("x25519", "x448")
}
_SSL_CONTEXT = {"ssl.SSLContext", "ssl.create_default_context"}
_SSL_SETTINGS = {"minimum_version", "maximum_version"}


def dotted_name(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (parent := dotted_name(node.value)):
        return f"{parent}.{node.attr}"
    return None


def _argument(call: ast.Call, index: int, name: str) -> ast.expr | None:
    if len(call.args) > index and not any(
        isinstance(arg, ast.Starred) for arg in call.args[: index + 1]
    ):
        return call.args[index]
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


class PythonDiscovery(ast.NodeVisitor):
    def __init__(self) -> None:
        self.imports: dict[str, str] = {}
        self.contexts: set[str] = set()
        self.detections: list[tuple[ast.AST, Detection]] = []

    def _resolve(self, node: ast.AST | None) -> str:
        head, separator, tail = (dotted_name(node) or "").partition(".")
        return f"{self.imports[head]}{separator}{tail}" if head in self.imports else ""

    def _forget(self, name: str) -> None:
        self.imports.pop(name, None)
        self.contexts.discard(name)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            name = alias.asname or alias.name.split(".", 1)[0]
            self._forget(name)
            self.imports[name] = alias.name if alias.asname else name

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            name = alias.asname or alias.name
            self._forget(name)
            if not node.level and node.module and name != "*":
                self.imports[name] = f"{node.module}.{alias.name}"

    def _function_scope(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for expression in (*node.decorator_list, *node.args.defaults, *node.args.kw_defaults):
            if expression is not None:
                self.visit(expression)
        outer_imports, outer_contexts = self.imports, self.contexts
        self.imports, self.contexts = outer_imports.copy(), set()
        arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
        arguments.extend(arg for arg in (node.args.vararg, node.args.kwarg) if arg)
        for arg in arguments:
            is_context = self._resolve(arg.annotation) == "ssl.SSLContext"
            self._forget(arg.arg)
            if is_context:
                self.contexts.add(arg.arg)
        for statement in node.body:
            self.visit(statement)
        self.imports, self.contexts = outer_imports, outer_contexts
        self._forget(node.name)

    visit_FunctionDef = _function_scope
    visit_AsyncFunctionDef = _function_scope

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        outer_imports, outer_contexts = self.imports, self.contexts
        self.imports, self.contexts = outer_imports.copy(), set()
        for statement in node.body:
            self.visit(statement)
        self.imports, self.contexts = outer_imports, outer_contexts
        self._forget(node.name)

    def _record_tls(self, node: ast.AST, setting: str, value: str, evidence: str) -> None:
        if detected := tls_detection("ssl", setting, value, evidence):
            self.detections.append((node, detected))

    def visit_Call(self, node: ast.Call) -> None:
        name = self._resolve(node.func)
        module, _, method = name.rpartition(".")
        if name == "hashlib.new":
            arg = _argument(node, 0, "name")
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                normalized = normalize_algorithm(arg.value)
                if normalized in _HASHLIB_HASHES:
                    self.detections.append((node, Detection("hashlib", normalized, "digest")))
        if name in _TRIPLE_DES_ALGORITHMS:
            self.detections.append((node, Detection(module, "3DES", "construct")))
        if name == "ssl.SSLContext":
            protocol = self._resolve(_argument(node, 0, "protocol"))
            if protocol.startswith("ssl.PROTOCOL_"):
                self._record_tls(
                    node, "protocol_version", protocol.removeprefix("ssl.PROTOCOL_"), protocol
                )
        if module == _EC and method in {
            "generate_private_key",
            "derive_private_key",
            "ECDSA",
            "ECDH",
        }:
            algorithm, operation = {
                "generate_private_key": ("EC", "key_generation"),
                "derive_private_key": ("EC", "key_import"),
                "ECDSA": ("ECDSA", "signature"),
                "ECDH": ("ECDH", "key_agreement"),
            }[method]
            curve = _argument(node, 0 if method == "generate_private_key" else 1, "curve")
            constructor = self._resolve(curve.func) if isinstance(curve, ast.Call) else ""
            curve_name = (
                constructor.removeprefix(f"{_EC}.")
                if method.endswith("private_key") and constructor.startswith(f"{_EC}.")
                else None
            )
            evidence = name if method == "derive_private_key" else None
            self.detections.append(
                (
                    node,
                    Detection(module, algorithm, operation, curve_metadata(curve_name), evidence),
                )
            )
        if module in _PYCRYPTO_ECC and method == "generate":
            curve = _argument(node, 0, "curve")
            literal = curve.value if isinstance(curve, ast.Constant) else None
            metadata = curve_metadata(literal if isinstance(literal, str) else None)
            self.detections.append((node, Detection(module, "EC", "key_generation", metadata)))
        if module in _XDH_KEYS and method in {"generate", "from_private_bytes"}:
            operation = "key_generation" if method == "generate" else "key_import"
            self.detections.append(
                (
                    node,
                    Detection(module, "ECDH", operation, curve_metadata(_XDH_KEYS[module]), name),
                )
            )
        self.generic_visit(node)

    def _assign(self, target: ast.expr, value: ast.expr | None) -> None:
        if isinstance(target, ast.Name):
            is_context = isinstance(value, ast.Call) and self._resolve(value.func) in _SSL_CONTEXT
            self._forget(target.id)
            if is_context:
                self.contexts.add(target.id)
        if not isinstance(target, ast.Attribute) or target.attr not in _SSL_SETTINGS:
            return
        receiver = target.value
        if not (
            (isinstance(receiver, ast.Name) and receiver.id in self.contexts)
            or (isinstance(receiver, ast.Call) and self._resolve(receiver.func) in _SSL_CONTEXT)
        ):
            return
        version = self._resolve(value)
        if version.startswith("ssl.TLSVersion."):
            self._record_tls(
                target, target.attr, version.rsplit(".", 1)[-1], f"{target.attr} = {version}"
            )

    def visit_Assign(self, node: ast.Assign) -> None:
        self.generic_visit(node)
        for target in node.targets:
            self._assign(target, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.generic_visit(node)
        self._assign(node.target, node.value)
