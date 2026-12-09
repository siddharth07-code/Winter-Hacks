from __future__ import annotations

import json
import posixpath
import re
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TypeVar

from .graph_imports import ImportIntent, safe_specifier
from .graph_inputs import GraphInputs, GraphLimitError, SourceUnit
from .graph_models import NodeKind, Resolution, stable_id

_PYTHON_STDLIB = frozenset(
    """
abc argparse ast asyncio base64 binascii builtins collections concurrent contextlib copy
csv dataclasses datetime decimal enum functools gzip hashlib hmac html http importlib inspect
io ipaddress itertools json logging math multiprocessing os pathlib platform queue random re
secrets shutil socket sqlite3 ssl stat string struct subprocess sys tempfile threading time
tomllib types typing unittest urllib uuid warnings xml zipfile
""".split()
)
_NODE_BUILTINS = frozenset(
    """
assert buffer child_process cluster console crypto dgram dns events fs http http2 https module
net os path perf_hooks process querystring readline stream string_decoder timers tls tty url
util v8 vm worker_threads zlib
""".split()
)
_GO_STDLIB = frozenset(
    """
archive bufio bytes cmp compress container context crypto database debug embed encoding errors
expvar flag fmt go hash html image index io iter log maps math mime net os path plugin reflect
regexp runtime slices sort strconv strings sync syscall testing text time unicode unique unsafe
""".split()
)
_NPM_PACKAGE = re.compile(r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_][A-Za-z0-9_.-]*")
_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
_PACKAGE_NAME = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*)")
_MAX_TS_PATH_TARGETS = 256
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Module:
    id: str
    language: str
    name: str


@dataclass(frozen=True, slots=True)
class ImportTarget:
    id: str
    kind: NodeKind
    label: str
    ecosystem: str
    status: Resolution
    rationale: str


def _internal(module: Module, status: Resolution, reason: str) -> ImportTarget:
    return ImportTarget(module.id, NodeKind.MODULE, module.name, module.language, status, reason)


def _library(ecosystem: str, name: str, reason: str) -> ImportTarget:
    return ImportTarget(
        stable_id("library", ecosystem, name),
        NodeKind.LIBRARY,
        name,
        ecosystem,
        Resolution.INFERRED,
        reason,
    )


def _unresolved(unit: SourceUnit, label: str, reason: str) -> ImportTarget:
    language = "node" if unit.language in {"typescript", "javascript"} else unit.language
    return ImportTarget(
        stable_id("unresolved", language, unit.path, label),
        NodeKind.UNRESOLVED,
        label,
        language,
        Resolution.UNRESOLVED,
        reason,
    )


def _nearest(path: str, settings: dict[str, T]) -> tuple[str, T] | None:
    for parent in PurePosixPath(path).parents:
        directory = parent.as_posix()
        if directory in settings:
            return directory, settings[directory]
    return None


def _normalized(directory: str, relative: str) -> str | None:
    path = posixpath.normpath(posixpath.join(directory, relative))
    if path.startswith(("/", "../")) or path == "..":
        return None
    return path


def _python_name(path: str) -> tuple[str, str, str]:
    parts = PurePosixPath(path).with_suffix("").parts
    origin = "src" if len(parts) > 1 and parts[0] == "src" else "."
    if origin == "src":
        parts = parts[1:]
    parents = parts if parts[-1] == "__init__" else parts[:-1]
    if parts[-1] == "__init__":
        parts, parents = parts[:-1], parents[:-1]
    return origin, ".".join(parts), ".".join(parents)


def _python_declarations(configs: dict[str, str]) -> dict[str, set[str]]:
    results: dict[str, set[str]] = defaultdict(set)
    for path, source in configs.items():
        filename = PurePosixPath(path)
        if filename.name not in {"requirements.txt", "pyproject.toml"}:
            continue
        if filename.name == "pyproject.toml":
            try:
                project = tomllib.loads(source).get("project")
            except (ValueError, RecursionError):
                continue
            values = project.get("dependencies") if isinstance(project, dict) else None
            values = values if isinstance(values, list) else []
        else:
            values = source.splitlines()
        for value in values:
            if isinstance(value, str) and (match := _PACKAGE_NAME.match(value.strip())):
                results[filename.parent.as_posix()].add(match[1].lower().replace("-", "_"))
    return results


@dataclass(frozen=True, slots=True)
class _TSConfig:
    base: str
    aliases: dict[str, tuple[str, ...]]
    has_base_url: bool


def _ts_configs(configs: dict[str, str]) -> dict[str, _TSConfig]:
    results = {}
    for path, content in configs.items():
        file = PurePosixPath(path)
        if file.name != "tsconfig.json":
            continue
        try:
            config = json.loads(content)
        except (ValueError, RecursionError):
            continue
        options = config.get("compilerOptions") if isinstance(config, dict) else None
        if not isinstance(options, dict):
            continue
        raw_base = options.get("baseUrl")
        base = _normalized(file.parent.as_posix(), raw_base if isinstance(raw_base, str) else ".")
        if base is None:
            continue
        aliases = {}
        target_count = 0
        raw_paths = options.get("paths")
        if isinstance(raw_paths, dict):
            for pattern, paths in raw_paths.items():
                if not isinstance(paths, list) or pattern.count("*") > 1:
                    continue
                target_count += max(1, len(paths))
                if target_count > _MAX_TS_PATH_TARGETS:
                    raise GraphLimitError("graph TypeScript path mapping limit exceeded")
                aliases[pattern] = tuple(
                    value for value in paths if isinstance(value, str) and value.count("*") <= 1
                )
        results[file.parent.as_posix()] = _TSConfig(base, aliases, isinstance(raw_base, str))
    return results


class ImportResolver:
    def __init__(self, inputs: GraphInputs) -> None:
        self.modules: dict[str, tuple[Module, ...]] = {}
        self._python: dict[str, list[tuple[str, Module]]] = defaultdict(list)
        self._java: dict[str, list[Module]] = defaultdict(list)
        self._go: dict[str, set[Module]] = defaultdict(set)
        self._js: dict[str, Module] = {}
        self._python_libraries = _python_declarations(inputs.configs)
        self._ts = _ts_configs(inputs.configs)
        self._go_modules = {
            PurePosixPath(path).parent.as_posix(): name
            for path, content in inputs.configs.items()
            if PurePosixPath(path).name == "go.mod"
            and (match := re.search(r'^\s*module\s+["`]?([^\s"`]+)', content, re.MULTILINE))
            and (name := safe_specifier(match[1]))
        }
        self._go_scope: dict[Module, str] = {}
        for unit in inputs.sources:
            self.modules[unit.path] = self._add(unit)

    def _add(self, unit: SourceUnit) -> tuple[Module, ...]:
        language, path = unit.language, unit.path
        if language == "python":
            origin, name, _ = _python_name(path)
            module = Module(stable_id("module", language, path), language, name or path)
            if name:
                self._python[name].append((origin, module))
            return (module,)
        if language == "java":
            modules = tuple(
                Module(stable_id("module", language, path, name), language, name)
                for name in dict.fromkeys(unit.declarations)
            )
            for module in modules:
                self._java[module.name].append(module)
            return modules or (Module(stable_id("module", language, path), language, path),)
        if language == "go" and unit.declarations:
            package = unit.declarations[0]
            directory = PurePosixPath(path).parent.as_posix()
            module_root = _nearest(path, self._go_modules)
            external_test = path.endswith("_test.go") and package.endswith("_test")
            name = f"{directory}:{package}"
            if module_root:
                root, import_prefix = module_root
                subpath = posixpath.relpath(directory, root)
                name = import_prefix if subpath == "." else f"{import_prefix}/{subpath}"
                if external_test:
                    name = f"{name} [{package}]"
            module = Module(stable_id("module", language, directory, package), language, name)
            if module_root and not external_test:
                self._go[name].add(module)
                self._go_scope[module] = module_root[0]
            return (module,)
        module = Module(stable_id("module", language, path), language, path)
        if language in {"javascript", "typescript"}:
            self._js[path] = module
        return (module,)

    def resolve(self, unit: SourceUnit, intent: ImportIntent) -> ImportTarget:
        if intent.specifier is None:
            return _unresolved(unit, "<unknown specifier>", "Specifier is dynamic or unsupported.")
        if unit.language == "python":
            return self._resolve_python(unit, intent)
        if unit.language == "java":
            return self._resolve_java(unit, intent)
        if unit.language == "go":
            return self._resolve_go(unit, intent)
        return self._resolve_javascript(unit, intent)

    def _resolve_python(self, unit: SourceUnit, intent: ImportIntent) -> ImportTarget:
        base = intent.specifier or ""
        origin, _, package = _python_name(unit.path)
        if intent.relative_level:
            parts = package.split(".") if package else []
            if intent.relative_level > len(parts):
                return _unresolved(
                    unit,
                    "." * min(intent.relative_level, 16) + base,
                    "Relative import has no matching package context.",
                )
            parts = parts[: len(parts) - intent.relative_level + 1]
            base = ".".join([*parts, base]) if base else ".".join(parts)
        top = base.partition(".")[0]
        child = f"{base}.{intent.member}" if intent.member and base else None
        for name in filter(None, (child, base)):
            candidates = [
                (root, module)
                for root, module in self._python.get(name, ())
                if not intent.relative_level or root == origin
            ]
            if len(candidates) > 1 or (
                candidates and not intent.relative_level and top in _PYTHON_STDLIB
            ):
                return _unresolved(unit, name, "Multiple local or standard module interpretations.")
            if len(candidates) == 1:
                root, module = candidates[0]
                inferred = name == child or (root == "src" and not intent.relative_level)
                return _internal(
                    module,
                    Resolution.INFERRED if inferred else Resolution.CONFIRMED,
                    "Resolved by a submodule or source-root convention."
                    if inferred
                    else "Import matches one local Python module.",
                )
        if not intent.relative_level and top in _PYTHON_STDLIB:
            return _library("python-stdlib", top, "Name matches a recognized Python stdlib module.")
        declared = _nearest(unit.path, self._python_libraries)
        if not intent.relative_level and declared and top.lower() in declared[1]:
            return _library(
                "pypi", top, "Import name matches a nearby Python distribution declaration."
            )
        return _unresolved(
            unit, child or base, "No matching Python module or recognized distribution."
        )

    def _resolve_java(self, unit: SourceUnit, intent: ImportIntent) -> ImportTarget:
        name = intent.specifier or ""
        if intent.construct != "wildcard_import":
            modules = self._java.get(name, [])
            if len(modules) == 1:
                return _internal(
                    modules[0], Resolution.CONFIRMED, "One local Java type declaration."
                )
            if len(modules) > 1:
                return _unresolved(
                    unit, name, "Multiple Java source declarations export this type."
                )
        if name.startswith(("java.", "javax.crypto", "javax.net", "javax.security")):
            return _library("jdk", name, "Import is in a recognized Java platform namespace.")
        return _unresolved(unit, name, "Java wildcard or classpath dependency needs build context.")

    def _resolve_go(self, unit: SourceUnit, intent: ImportIntent) -> ImportTarget:
        name = intent.specifier or ""
        modules = self._go.get(name, set())
        scope = _nearest(unit.path, self._go_modules)
        if len(modules) == 1:
            module = next(iter(modules))
            same_module = scope is not None and scope[0] == self._go_scope[module]
            return _internal(
                module,
                Resolution.CONFIRMED if same_module else Resolution.INFERRED,
                "Path matches a package in the same go.mod module."
                if same_module
                else "Path matches a local package in another go.mod module.",
            )
        local_prefix = scope and (name == scope[1] or name.startswith(f"{scope[1]}/"))
        if len(modules) > 1 or local_prefix:
            return _unresolved(
                unit, name, "Go module path is ambiguous or its local package is absent."
            )
        first = name.partition("/")[0]
        if first in _GO_STDLIB and not name.startswith(("./", "../")):
            return _library(
                "go-stdlib", name, "Path is in a recognized Go standard library namespace."
            )
        if "." in first and first not in {".", ".."} and "/" in name:
            return _library("go", name, "Path has the form of an external Go package.")
        return _unresolved(unit, name, "No matching local Go module or recognized package path.")

    def _js_candidates(self, path: str | None) -> set[Module]:
        if path is None:
            return set()
        if path in self._js:
            return {self._js[path]}
        extension = PurePosixPath(path).suffix
        candidates = []
        if extension == ".js":
            candidates = [path.removesuffix(extension) + alt for alt in (".ts", ".tsx")]
        elif extension not in _JS_EXTENSIONS:
            candidates = [path + ext for ext in _JS_EXTENSIONS]
            candidates.extend(posixpath.join(path, f"index{ext}") for ext in _JS_EXTENSIONS)
        return {self._js[candidate] for candidate in candidates if candidate in self._js}

    def _js_alias(self, path: str, name: str) -> tuple[set[Module], bool]:
        config_entry = _nearest(path, self._ts)
        if config_entry is None:
            return set(), False
        _, config = config_entry
        if name in config.aliases:
            return (
                {
                    module
                    for target in config.aliases[name]
                    for module in self._js_candidates(_normalized(config.base, target))
                },
                True,
            )
        matches = []
        for pattern, targets in config.aliases.items():
            prefix, wildcard, suffix = pattern.partition("*")
            if (
                wildcard
                and name.startswith(prefix)
                and name.endswith(suffix)
                and (len(name) >= len(prefix) + len(suffix))
            ):
                captured = name[len(prefix) : len(name) - len(suffix)]
                matches.append((len(prefix), targets, captured))
        if matches:
            longest = max(length for length, _, _ in matches)
            candidates = set()
            for length, targets, captured in matches:
                if length == longest:
                    for target in targets:
                        candidates.update(
                            self._js_candidates(
                                _normalized(config.base, target.replace("*", captured))
                            )
                        )
            return candidates, True
        if config.has_base_url:
            return self._js_candidates(_normalized(config.base, name)), False
        return set(), False

    def _resolve_javascript(self, unit: SourceUnit, intent: ImportIntent) -> ImportTarget:
        name = intent.specifier or ""
        is_relative = name in {".", ".."} or name.startswith(("./", "../"))
        if is_relative:
            base = PurePosixPath(unit.path).parent.as_posix()
            path = _normalized(base, name)
            candidates = self._js_candidates(path)
            matched_alias = False
        else:
            path = None
            candidates, matched_alias = self._js_alias(unit.path, name)
        if len(candidates) == 1:
            module = next(iter(candidates))
            exact = path in self._js and intent.construct in {"import", "export_from"}
            return _internal(
                module,
                Resolution.CONFIRMED if exact else Resolution.INFERRED,
                "Literal relative path names one local file."
                if exact
                else "Resolved through a JS/TS path convention or conditional import syntax.",
            )
        if is_relative or candidates or matched_alias:
            return _unresolved(unit, name, "Local JS/TS path has no unique supported target.")
        first = name.removeprefix("node:").partition("/")[0]
        if first in _NODE_BUILTINS and (name.startswith("node:") or ":" not in name):
            return _library(
                "node-stdlib", first, "Specifier matches a recognized Node.js built-in."
            )
        parts = name.split("/")
        package = "/".join(parts[:2]) if name.startswith("@") else parts[0]
        if _NPM_PACKAGE.fullmatch(package):
            return _library(
                "npm", package, "Bare import follows the npm package naming convention."
            )
        return _unresolved(unit, name, "JS/TS specifier needs an unsupported resolution rule.")
