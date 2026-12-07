from __future__ import annotations

import json
import re
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .scanner import IGNORED_DIRECTORIES

PYTHON_CRYPTO_PACKAGES = {
    "argon2-cffi",
    "bcrypt",
    "cryptography",
    "passlib",
    "pycryptodome",
    "pycryptodomex",
    "pyjwt",
    "pynacl",
    "pyopenssl",
}

NODE_CRYPTO_PACKAGES = {
    "@noble/ciphers",
    "@noble/curves",
    "@noble/hashes",
    "argon2",
    "bcrypt",
    "bcryptjs",
    "crypto-js",
    "jose",
    "jsonwebtoken",
    "libsodium-wrappers",
    "node-forge",
    "tweetnacl",
}


@dataclass(frozen=True, slots=True)
class DeclaredDependency:
    ecosystem: str
    name: str
    version_constraint: str | None
    manifest: str
    scope: str
    crypto_relevant: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_ignored(path: Path) -> bool:
    return any(part in IGNORED_DIRECTORIES for part in path.parts)


def _python_requirement(value: str) -> tuple[str, str | None]:
    requirement = value.split(";", 1)[0].strip()
    match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^]]+\])?\s*(.*)$", requirement)
    if not match:
        return requirement.lower(), None
    name = match.group(1).lower().replace("_", "-")
    constraint = match.group(2).strip() or None
    return name, constraint


def _parse_pyproject(path: Path, base: Path) -> list[DeclaredDependency]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    relative = path.relative_to(base).as_posix()
    declared: list[DeclaredDependency] = []

    project = data.get("project", {})
    groups: list[tuple[str, list[str]]] = [("runtime", project.get("dependencies", []))]
    for group, values in project.get("optional-dependencies", {}).items():
        groups.append((f"optional:{group}", values))

    poetry = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
    poetry_values = [
        f"{name}{value if isinstance(value, str) else ''}"
        for name, value in poetry.items()
        if name.lower() != "python"
    ]
    groups.append(("runtime", poetry_values))

    for scope, values in groups:
        for value in values:
            name, constraint = _python_requirement(value)
            declared.append(
                DeclaredDependency(
                    ecosystem="pypi",
                    name=name,
                    version_constraint=constraint,
                    manifest=relative,
                    scope=scope,
                    crypto_relevant=name in PYTHON_CRYPTO_PACKAGES,
                )
            )
    return declared


def _parse_requirements(path: Path, base: Path) -> list[DeclaredDependency]:
    relative = path.relative_to(base).as_posix()
    declared: list[DeclaredDependency] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        name, constraint = _python_requirement(line)
        declared.append(
            DeclaredDependency(
                ecosystem="pypi",
                name=name,
                version_constraint=constraint,
                manifest=relative,
                scope="runtime",
                crypto_relevant=name in PYTHON_CRYPTO_PACKAGES,
            )
        )
    return declared


def _parse_package_json(path: Path, base: Path) -> list[DeclaredDependency]:
    data = json.loads(path.read_text(encoding="utf-8"))
    relative = path.relative_to(base).as_posix()
    declared: list[DeclaredDependency] = []
    sections = (
        ("runtime", "dependencies"),
        ("development", "devDependencies"),
        ("optional", "optionalDependencies"),
        ("peer", "peerDependencies"),
    )
    for scope, section in sections:
        for name, constraint in data.get(section, {}).items():
            normalized = name.lower()
            declared.append(
                DeclaredDependency(
                    ecosystem="npm",
                    name=normalized,
                    version_constraint=str(constraint),
                    manifest=relative,
                    scope=scope,
                    crypto_relevant=normalized in NODE_CRYPTO_PACKAGES,
                )
            )
    return declared


def discover_dependencies(target: str | Path) -> list[DeclaredDependency]:
    root = Path(target).resolve()
    base = root.parent if root.is_file() else root
    candidates = [root] if root.is_file() else root.rglob("*")
    dependencies: list[DeclaredDependency] = []
    for path in candidates:
        if not path.is_file() or _is_ignored(path):
            continue
        try:
            if path.name == "pyproject.toml":
                dependencies.extend(_parse_pyproject(path, base))
            elif path.name in {"requirements.txt", "requirements-dev.txt"}:
                dependencies.extend(_parse_requirements(path, base))
            elif path.name == "package.json":
                dependencies.extend(_parse_package_json(path, base))
        except (OSError, UnicodeError, json.JSONDecodeError, tomllib.TOMLDecodeError):
            continue

    unique = {
        (item.ecosystem, item.name, item.version_constraint, item.manifest, item.scope): item
        for item in dependencies
    }
    return sorted(
        unique.values(), key=lambda item: (item.manifest, item.ecosystem, item.name, item.scope)
    )
