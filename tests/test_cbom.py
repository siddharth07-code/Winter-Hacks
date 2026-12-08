import zipfile
from pathlib import Path

import pytest

from ecdat.cbom import build_cbom, generate_cbom
from ecdat.dependencies import discover_dependencies
from ecdat.scanner import scan_path

FIXTURES = Path(__file__).parent / "fixtures"


def test_discovers_crypto_dependencies_in_python_and_node_manifests() -> None:
    dependencies = discover_dependencies(FIXTURES)
    crypto = {(item.ecosystem, item.name) for item in dependencies if item.crypto_relevant}

    assert crypto == {
        ("npm", "crypto-js"),
        ("npm", "jose"),
        ("pypi", "argon2-cffi"),
        ("pypi", "cryptography"),
    }
    assert any(item.name == "next" and not item.crypto_relevant for item in dependencies)
    assert any(item.name == "fastapi" and not item.crypto_relevant for item in dependencies)


def test_builds_cyclonedx_16_cbom_with_native_crypto_assets() -> None:
    report = scan_path(FIXTURES)
    dependencies = discover_dependencies(FIXTURES)
    cbom = build_cbom(
        report,
        dependencies,
        application_name="fixture-app",
        timestamp="2026-12-07T00:00:00+00:00",
        serial_number="urn:uuid:00000000-0000-4000-8000-000000000001",
    )

    assert cbom["bomFormat"] == "CycloneDX"
    assert cbom["specVersion"] == "1.6"
    assert cbom["metadata"]["component"]["name"] == "fixture-app"

    crypto_assets = [
        component for component in cbom["components"] if component["type"] == "cryptographic-asset"
    ]
    libraries = [component for component in cbom["components"] if component["type"] == "library"]
    assert {component["name"] for component in crypto_assets} == {
        "3DES",
        "AES",
        "DES",
        "ECDSA",
        "Elliptic Curve",
        "MD5",
        "RSA",
        "SHA-1",
        "SHA-224",
        "SHA-256",
    }
    assert {component["name"] for component in libraries} == {
        "argon2-cffi",
        "cryptography",
        "crypto-js",
        "jose",
    }
    component_refs = [component["bom-ref"] for component in cbom["components"]]
    assert len(component_refs) == len(set(component_refs))

    rsa = next(component for component in crypto_assets if component["name"] == "RSA")
    assert rsa["cryptoProperties"]["assetType"] == "algorithm"
    assert rsa["cryptoProperties"]["algorithmProperties"]["primitive"] == "pke"
    assert len(rsa["evidence"]["occurrences"]) == 9
    assert all("location" in item and "line" in item for item in rsa["evidence"]["occurrences"])

    root_dependency = cbom["dependencies"][0]
    assert root_dependency["ref"] == "application/fixture-app"
    assert set(root_dependency["dependsOn"]) == {
        component["bom-ref"] for component in cbom["components"]
    }


@pytest.mark.parametrize("as_zip", [False, True])
def test_java_and_go_cbom_occurrences(tmp_path: Path, as_zip: bool) -> None:
    target = FIXTURES
    if as_zip:
        target = tmp_path / "mixed.zip"
        with zipfile.ZipFile(target, "w") as archive:
            for name in ("JavaCrypto.java", "go_crypto.go"):
                archive.write(FIXTURES / name, arcname=f"project/{name}")

    cbom = generate_cbom(target)
    sha256 = next(component for component in cbom["components"] if component["name"] == "SHA-256")
    properties = {item["name"]: item["value"] for item in sha256["properties"]}
    assert {"java.security.MessageDigest", "crypto/sha256"} <= set(
        properties["ecdat:libraries"].split(",")
    )

    occurrences = sha256["evidence"]["occurrences"]
    prefix = "project/" if as_zip else ""
    locations = {
        item["location"]: (item["line"], item["offset"], item["additionalContext"])
        for item in occurrences
    }
    assert locations[f"{prefix}JavaCrypto.java"] == (
        8,
        8,
        'MessageDigest.getInstance("SHA-256", "SUN")',
    )
    assert locations[f"{prefix}go_crypto.go"] == (16, 8, "digest.Sum256(data)")
