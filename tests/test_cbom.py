from pathlib import Path

from ecdat.cbom import build_cbom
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
        "AES",
        "DES",
        "MD5",
        "RSA",
        "SHA-1",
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
    assert len(rsa["evidence"]["occurrences"]) == 2
    assert all("location" in item and "line" in item for item in rsa["evidence"]["occurrences"])

    root_dependency = cbom["dependencies"][0]
    assert root_dependency["ref"] == "application/fixture-app"
    assert set(root_dependency["dependsOn"]) == {
        component["bom-ref"] for component in cbom["components"]
    }
