from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass

from tree_sitter import Node

from .scanner import _parser_for
from .syntax import named_children, node_text, string_literal, walk_tree

_SAFE_SPECIFIER = re.compile(r"[A-Za-z0-9_./@:#$+\-]{1,256}", re.ASCII)
_JAVA_TYPES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}


@dataclass(frozen=True, slots=True)
class ImportIntent:
    specifier: str | None
    construct: str
    line: int
    column: int
    aliases: tuple[str, ...] = ()
    relative_level: int = 0
    member: str | None = None


def safe_specifier(value: str | None) -> str | None:
    if value and ":" not in value.removeprefix("node:") and _SAFE_SPECIFIER.fullmatch(value):
        return value
    return None


def _python_imports(root: ast.AST) -> Iterator[ImportIntent]:
    for node in ast.walk(root):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield ImportIntent(
                    "*" if alias.name == "*" else safe_specifier(alias.name),
                    "import",
                    alias.lineno,
                    alias.col_offset + 1,
                    (alias.asname,) if alias.asname and safe_specifier(alias.asname) else (),
                )
        elif isinstance(node, ast.ImportFrom):
            if node.module == "__future__" and node.level == 0:
                continue
            for alias in node.names:
                module = safe_specifier(node.module) if node.module else ""
                yield ImportIntent(
                    module,
                    "from_import",
                    alias.lineno,
                    alias.col_offset + 1,
                    (alias.asname,) if alias.asname and safe_specifier(alias.asname) else (),
                    node.level,
                    safe_specifier(alias.name),
                )


def _intent(
    node: Node,
    value: str | None,
    construct: str,
    aliases: tuple[str, ...] = (),
) -> ImportIntent:
    return ImportIntent(
        safe_specifier(value),
        construct,
        node.start_point.row + 1,
        node.start_point.column + 1,
        aliases,
    )


def _js_aliases(node: Node) -> tuple[str, ...]:
    aliases: list[str] = []
    for child in named_children(node):
        if child.type not in {"import_clause", "import_require_clause"}:
            continue
        for clause in named_children(child):
            if clause.type == "identifier" and (name := safe_specifier(node_text(clause))):
                aliases.append(name)
            if clause.type == "namespace_import":
                aliases.extend(
                    name
                    for item in named_children(clause)
                    if item.type == "identifier" and (name := safe_specifier(node_text(item)))
                )
            if clause.type == "named_imports":
                aliases.extend(
                    name
                    for item in named_children(clause)
                    if (name := safe_specifier(node_text(item.child_by_field_name("alias"))))
                )
    return tuple(sorted(set(aliases)))


def _js_require_binding(node: Node) -> tuple[str, ...]:
    parent = node.parent
    if parent is None or parent.type != "variable_declarator":
        return ()
    binding = parent.child_by_field_name("name")
    if binding is None:
        return ()
    if binding.type == "identifier":
        name = safe_specifier(node_text(binding))
        return (name,) if name else ()
    if binding.type != "object_pattern":
        return ()
    aliases = (
        safe_specifier(
            node_text(item.child_by_field_name("value") if item.type == "pair_pattern" else item)
        )
        for item in named_children(binding)
    )
    return tuple(sorted({alias for alias in aliases if alias}))


def _javascript_imports(root: Node) -> Iterator[ImportIntent]:
    for node in walk_tree(root):
        if node.has_error:
            continue
        if node.type in {"import_statement", "export_statement"}:
            source = node.child_by_field_name("source")
            kind = "import" if node.type == "import_statement" else "export_from"
            if source is None:
                for scope in named_children(node):
                    if scope.type == "import_require_clause":
                        source = scope.child_by_field_name("source")
                        kind = "require"
                        break
            if source is not None:
                yield _intent(node, string_literal(source), kind, _js_aliases(node))
        if node.type == "call_expression":
            function = node.child_by_field_name("function")
            name = node_text(function)
            if name not in {"require", "import"}:
                continue
            args = named_children(node.child_by_field_name("arguments"))
            if args:
                aliases = _js_require_binding(node) if name == "require" else ()
                yield _intent(
                    node,
                    string_literal(args[0]),
                    "require" if name == "require" else "dynamic_import",
                    aliases,
                )


def _qualified_java(node: Node | None) -> str:
    if node is None:
        return ""
    return ".".join(node_text(child) for child in walk_tree(node) if child.type == "identifier")


def _java_package(root: Node) -> str:
    for node in named_children(root):
        if node.type == "package_declaration":
            return next(
                (
                    _qualified_java(child)
                    for child in named_children(node)
                    if child.type in {"identifier", "scoped_identifier"}
                ),
                "",
            )
    return ""


def _java_imports(root: Node) -> Iterator[ImportIntent]:
    for node in named_children(root):
        if node.type != "import_declaration" or node.has_error:
            continue
        path = next(
            (
                _qualified_java(child)
                for child in named_children(node)
                if child.type in {"identifier", "scoped_identifier"}
            ),
            "",
        )
        static = any(child.type == "static" for child in node.children)
        wildcard = any(child.type == "asterisk" for child in named_children(node))
        kind = "static_import" if static else "wildcard_import" if wildcard else "import"
        member = "*" if wildcard else None
        if static and not wildcard:
            path, _, member = path.rpartition(".")
        yield ImportIntent(
            safe_specifier(path),
            kind,
            node.start_point.row + 1,
            node.start_point.column + 1,
            member=member,
        )


def _go_imports(root: Node) -> Iterator[ImportIntent]:
    for node in named_children(root):
        if node.type != "import_declaration":
            continue
        for spec in walk_tree(node):
            if spec.type != "import_spec" or spec.has_error:
                continue
            value = node_text(spec.child_by_field_name("path"))
            name = safe_specifier(node_text(spec.child_by_field_name("name")))
            yield _intent(spec, value[1:-1], "import", (name,) if name else ())


def parse_imports(source: str, suffix: str) -> tuple[tuple[str, ...], Iterator[ImportIntent], bool]:
    if suffix == ".py":
        return (), _python_imports(ast.parse(source)), False
    root = _parser_for(suffix).parse(source.encode()).root_node
    if suffix == ".java":
        package = _java_package(root)
        types = tuple(
            f"{package}.{name}" if package else name
            for node in named_children(root)
            if node.type in _JAVA_TYPES and (name := node_text(node.child_by_field_name("name")))
        )
        return types, _java_imports(root), root.has_error
    if suffix == ".go":
        package = next(
            (
                node_text(child)
                for node in named_children(root)
                if node.type == "package_clause"
                for child in named_children(node)
                if child.type == "package_identifier"
            ),
            "",
        )
        return (package,) if package else (), _go_imports(root), root.has_error
    return (), _javascript_imports(root), root.has_error
