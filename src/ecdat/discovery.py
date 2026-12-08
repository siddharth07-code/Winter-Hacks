from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Detection:
    library: str
    algorithm: str
    operation: str
    metadata: dict[str, object] = field(default_factory=dict)
    evidence: str | None = None


_CURVE_ALIASES = {
    "p192": "secp192r1",
    "prime192v1": "secp192r1",
    "p224": "secp224r1",
    "p256": "secp256r1",
    "prime256v1": "secp256r1",
    "p384": "secp384r1",
    "p521": "secp521r1",
    "x25519": "x25519",
    "x448": "x448",
}
_NAMED_CURVE = re.compile(r"(?:secp|sect)\d+[kr]\d|brainpoolp\d+r1")


def curve_metadata(name: str | None) -> dict[str, object]:
    if name is None:
        return {}
    name = name.lower()
    curve = _CURVE_ALIASES.get(name.replace("-", ""))
    if curve is None and _NAMED_CURVE.fullmatch(name):
        curve = name
    return {"named_curve": curve} if curve is not None else {}


def tls_detection(library: str, setting: str, version: str, evidence: str) -> Detection | None:
    match = re.fullmatch(r"TLSv?1(?:[._]([0-3]))?(?:_method)?", version)
    if match is None:
        return None
    return Detection(
        library,
        "TLS",
        setting,
        {
            "setting": setting,
            "configured_version": f"TLS 1.{match[1] or '0'}",
            "negotiated_version": None,
        },
        evidence,
    )
