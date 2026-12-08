from collections.abc import Iterator

from tree_sitter import Node


def node_text(node: Node | None) -> str:
    return (node.text or b"").decode() if node is not None else ""


def walk_tree(node: Node) -> Iterator[Node]:
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(reversed(current.children))


def named_children(node: Node | None) -> list[Node]:
    return [child for child in node.named_children if not child.is_extra] if node else []


def string_literal(node: Node | None) -> str | None:
    if node is None or node.type not in {"string", "string_literal"}:
        return None
    text = node_text(node)
    if len(text) >= 2 and text[0] in {"'", '"'} and text[0] == text[-1]:
        value = text[1:-1]
        if not any(character in value for character in ("\\", "\n", "\r", text[0])):
            return value
    return None
