from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

from ecdat.api_engine import _public_scan, process_archive
from ecdat.api_models import ApiSettings, Artifact
from ecdat.cli import main
from ecdat.corpus import ingest
from ecdat.corpus_fetch import CorpusError
from ecdat.finding_evidence import evidence_for_findings, load_findings
from ecdat.finding_guidance import guidance_for_findings
from ecdat.models import REDACTED_SOURCE_EVIDENCE, Primitive, ScanReport
from ecdat.retrieval import (
    RetrievalIndex,
    _document_counts,
    _semantic_model,
    build_index,
)
from ecdat.retrieval_chunks import Chunk
from ecdat.scanner import scan_path, scan_source

# Used for the offline tests and for the demonstration against the cached corpus.
DEMO = """\
import hashlib
import ssl
from cryptography.hazmat.primitives.asymmetric import rsa

context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
context.minimum_version = ssl.TLSVersion.TLSv1
context.maximum_version = ssl.TLSVersion.TLSv1_1
context.minimum_version = ssl.TLSVersion.TLSv1_2
context.maximum_version = ssl.TLSVersion.TLSv1_3
hashlib.sha1(b"fixture")
hashlib.md5(b"fixture")
hashlib.sha256(b"fixture")
rsa.generate_private_key(public_exponent=65537, key_size=1024)
rsa.generate_private_key(public_exponent=65537, key_size=bits)
"""
EXPLICIT_TLS = "import ssl\nssl.SSLContext(ssl.PROTOCOL_TLSv1)\n"
HASH_OPERATIONS = """\
const {createHash, createHmac} = require('crypto');
createHash('sha1').update(value);
createHmac('sha1', key).update(value);
crypto.subtle.digest('SHA-1', value);
"""

RFC = (
    b"Request for Comments: 9325\n"
    b"1.  Introduction\n"
    b"3.  Recommendations\n"
    b"3.1.  Protocol Versions\n"
    b"3.1.1.  SSL/TLS Protocol Versions\n"
    b"Implementations MUST NOT negotiate TLS version 1.0.\n"
    b"Implementations MUST NOT negotiate TLS version 1.1.\n"
    b"Implementations MUST support TLS 1.2.\n"
    b"Implementations SHOULD support TLS 1.3.\n"
    b"3.1.2.  DTLS Protocol Versions\n"
    b"Implementations MUST NOT negotiate DTLS version 1.1.\n"
)


def _chunk(
    source: str, excerpt: str, *, section: str | None = None, page: int | None = None, start=0
) -> Chunk:
    anchor = f"section-{section}" if section else f"page={page}"
    return Chunk(
        id=f"{source}-{anchor}-{start}",
        text=excerpt,
        source_id=source,
        publication=source.upper(),
        revision="fixture revision",
        status="superseded",
        superseded_by="fictional-successor",
        sha256="a" * 64,
        section_id=section,
        heading=None,
        hierarchy=(),
        page_start=page,
        page_end=page,
        citation_url=f"https://example.test/{source}#{anchor}",
        start_char=start,
        end_char=start + len(excerpt),
    )


def _index(*chunks: Chunk) -> RetrievalIndex:
    counts = [_document_counts(chunk) for chunk in chunks]
    frequencies = {
        term: sum(term in count for count in counts) for count in counts for term in count
    }
    return RetrievalIndex(list(chunks), *_semantic_model(counts, frequencies))


def test_cli_evidence_defaults_to_bm25_and_preserves_rfc_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "corpus"
    assert ingest(root, ["rfc-9325"], fetch=lambda _: RFC)["results"][0]["status"] == "ingested"
    build_index(root)
    report = tmp_path / "scan.json"
    findings = scan_source(DEMO, "repo/source.py", ".py")
    report.write_text(
        json.dumps(
            {"schema_version": "1.0", "findings": [finding.to_dict() for finding in findings]}
        )
    )
    monkeypatch.setattr(
        "sys.argv", ["qyphra", "corpus", "--directory", str(root), "evidence", str(report)]
    )

    assert main() == 0
    raw = capsys.readouterr().out
    output = json.loads(raw)
    assert output["method"] == "bm25"
    first, second, third, fourth, *_ = output["findings"]
    for row, line in zip((first, second, third, fourth), range(6, 10), strict=True):
        assert (row["file"], row["line"], row["status"]) == ("repo/source.py", line, "matched")
        (hit,) = row["results"]
        assert hit["publication"] and hit["revision"] == "RFC 9325"
        assert hit["sha256"] == sha256(RFC).hexdigest()
        assert hit["citation_url"].endswith("#section-3.1.1")
        assert hit["status"] == "final" and hit["superseded_by"] is None
        assert hit["excerpt"] == RFC.decode()[hit["start_char"] : hit["end_char"]]
    assert first["configured_tls_version"] == "TLS 1.0"
    assert first["tls_setting"] == "minimum_version"
    assert main() == 0
    assert capsys.readouterr().out == raw


def test_lookup_preserves_rank_and_chooses_passage_with_sha1_caveat() -> None:
    shallow = _chunk(
        "sp-800-131a-r2",
        "SHA-1 hash functions: non-digital signature applications require collision resistance. "
        "SHA-1 hash functions: non-digital signature applications require collision resistance.",
        page=25,
    )
    qualified = _chunk(
        "sp-800-131a-r2",
        "SHA-1 for non-digital signature applications that do not require collision resistance.",
        page=25,
        start=125,
    )
    unrelated = _chunk("rfc-4055", "MD5 with RSA is listed for signatures.", section="5")
    index = _index(shallow, qualified, unrelated)
    findings = scan_source(DEMO, "source.py", ".py")[4:7]
    sha, md5, unsupported = evidence_for_findings(index, findings)["findings"]

    assert index.search(sha["query"], "bm25")[0]["id"] == shallow.id
    (hit,) = sha["results"]
    assert hit["evidence_rank"] == hit["retrieval_rank"] == 1
    assert hit["excerpt"] == qualified.text and hit["start_char"] == 125
    assert hit["page_start"] == 25 and hit["status"] == "superseded"
    assert hit["superseded_by"] == "fictional-successor"
    assert md5["status"] == "no_qualifying_evidence" and md5["query"] and not md5["results"]
    assert unsupported["status"] == "unsupported" and unsupported["query"] is None


def test_rsa_separates_key_size_context_and_does_not_infer_issuer_parameters() -> None:
    signature = _chunk(
        "fips-186-5",
        "RSA digital signatures require a modulus greater than or equal to 2048 bits.",
        page=25,
    )
    strength = _chunk(
        "sp-800-57-pt1-r5",
        "Table 2: Comparable security strengths IFC (RSA) k = 1024.",
        page=67,
    )
    index = _index(signature, strength)
    explicit, unknown = scan_source(DEMO, "source.py", ".py")[-2:]
    certificate = replace(
        explicit,
        primitive=Primitive.CERTIFICATE,
        metadata={"subject_public_key_algorithm": "RSA", "subject_public_key_size_bits": 1024},
    )
    issuer_only = replace(
        certificate,
        metadata={
            "subject_public_key_algorithm": "EC",
            "certificate_signature_algorithm": "sha256WithRSAEncryption",
        },
    )
    generation, dynamic, subject, other = evidence_for_findings(
        index, [explicit, unknown, certificate, issuer_only]
    )["findings"]

    assert generation["key_size_bits"] == 1024 and "1024" in generation["query"]
    assert {hit["source_id"] for hit in generation["results"]} == {
        signature.source_id,
        strength.source_id,
    }
    assert dynamic["status"] == "matched" and dynamic["key_size_bits"] is None
    assert {hit["source_id"] for hit in dynamic["results"]} == {
        signature.source_id,
        strength.source_id,
    }
    assert subject["role"] == "certificate_subject_key"
    assert [hit["source_id"] for hit in subject["results"]] == [strength.source_id]
    assert other["status"] == "unsupported"


def test_malformed_report_error_omits_input(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text('{"schema_version":"1.0","findings":[{"evidence":"source secret"}]}')
    with pytest.raises(CorpusError, match="expected a Qyphra scan") as error:
        load_findings(report)
    assert "source secret" not in str(error.value)


def test_guidance_cli_distinguishes_tls_settings_and_preserves_obligation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "corpus"
    ingest(root, ["rfc-9325"], fetch=lambda _: RFC)
    build_index(root)
    findings = scan_source(DEMO + EXPLICIT_TLS, "repo/source.py", ".py")
    report = tmp_path / "scan.json"
    report.write_text(json.dumps(ScanReport(".", findings, 1, 0, []).to_dict()))
    monkeypatch.setattr(
        "sys.argv", ["qyphra", "corpus", "--directory", str(root), "guidance", str(report)]
    )
    assert main() == 0
    raw = capsys.readouterr().out
    rows = json.loads(raw)["findings"]
    tls = [row for row in rows if row["observation"]["algorithm"] == "TLS"]
    assert [row["observation"]["setting_kind"] for row in tls] == [
        "minimum",
        "maximum",
        "minimum",
        "maximum",
        "explicit selector",
    ]
    assert [row["status"] for row in tls] == [
        "recommendation",
        "recommendation",
        "manual_review",
        "manual_review",
        "recommendation",
    ]
    assert [row["evidence"][0]["supports"][0]["level"] for row in tls] == [
        "MUST NOT",
        "MUST NOT",
        "MUST",
        "SHOULD",
        "MUST NOT",
    ]
    assert len({row["action"] for row in (tls[0], tls[1], tls[4])}) == 3
    for row in tls:
        assert row["observation"]["negotiated_version"] is None
        (hit,) = row["evidence"]
        assert row["file"] == "repo/source.py" and row["line"] > 0
        assert hit["excerpt"] == RFC.decode()[hit["start_char"] : hit["end_char"]]
        assert hit["publication"] and hit["revision"] == "RFC 9325"
        assert hit["sha256"] == sha256(RFC).hexdigest()
        assert hit["section_id"] == "3.1.1" and hit["status"] == "final"
    assert main() == 0
    assert capsys.readouterr().out == raw


def test_hash_guidance_withholds_when_use_or_evidence_is_unknown() -> None:
    sha = replace(
        _chunk(
            "sp-800-131a-r2",
            "SHA-1 is acceptable for non-digital signature applications that do not require "
            "collision resistance.",
            page=25,
        ),
        status="final",
        superseded_by=None,
    )
    findings = scan_source(DEMO, "source.py", ".py")[4:7]
    hmac = scan_source(
        "const {createHmac} = require('crypto'); createHmac('sha1', secret);",
        "hash.js",
        ".js",
    )
    unkeyed, md5, unsupported, keyed = guidance_for_findings(_index(sha), findings + hmac)[
        "findings"
    ]
    assert unkeyed["reason"] == "hash_use_case_unknown"
    assert unkeyed["observation"]["operation"] == "hashing"
    assert unkeyed["evidence"][0]["supports"][0]["level"] == "acceptable_with_conditions"
    assert unkeyed["evidence"][0]["page_start"] == 25
    assert md5["reason"] == "no_qualifying_evidence"
    assert unsupported["reason"] == "unsupported"
    assert keyed["observation"]["operation"] == "authentication" and not keyed["evidence"]
    assert all(row["status"] == "manual_review" for row in (unkeyed, md5, unsupported, keyed))


def test_guidance_cli_accepts_api_report_and_preserves_redacted_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "corpus"
    ingest(root, ["rfc-9325"], fetch=lambda _: RFC)
    build_index(root)
    findings = scan_source(DEMO, "source.py", ".py")[-2:]
    report = tmp_path / "findings.json"
    report.write_text(json.dumps(_public_scan(ScanReport(".", findings, 1, 0, [])).to_dict()))
    monkeypatch.setattr(
        "sys.argv", ["qyphra", "corpus", "--directory", str(root), "guidance", str(report)]
    )
    assert main() == 0
    for row in json.loads(capsys.readouterr().out)["findings"]:
        assert row["status"] == "manual_review" and row["reason"] == "rsa_size_unknown"
        assert row["observation"]["key_size_bits"] is None
        assert row["observation"]["key_size_status"] == "redacted_or_unavailable"


def test_guidance_rsa_requires_applicable_signing_use_and_current_evidence() -> None:
    fips = replace(
        _chunk(
            "fips-186-5",
            "RSA digital signatures require an even integer modulus length greater than or equal "
            "to 2048 bits.",
            page=25,
        ),
        status="final",
        superseded_by=None,
    )
    generated, dynamic = scan_source(DEMO, "source.py", ".py")[-2:]
    signing = replace(generated, metadata={"key_usage": "signing"})
    odd = replace(signing, metadata={"key_usage": "signing", "key_size_bits": 2049})
    adequate = replace(signing, metadata={"key_usage": "signing", "key_size_bits": 2048})
    generic, unresolved, small, odd_size, size_only = guidance_for_findings(
        _index(fips), [generated, dynamic, signing, odd, adequate]
    )["findings"]
    assert generic["reason"] == "rsa_usage_or_profile_unknown"
    assert unresolved["observation"]["key_size_status"] == "unresolved"
    assert small["observation"]["key_size_bits"] == 1024
    assert small["evidence"][0]["supports"][0]["level"] == "requirement"
    assert small["status"] == odd_size["status"] == "recommendation"
    assert size_only["reason"] == "rsa_other_requirements_unknown"
    archival = replace(fips, status="superseded", superseded_by="successor")
    (row,) = guidance_for_findings(_index(archival), [signing])["findings"]
    assert row["status"] == "manual_review"
    assert row["reason"] == "superseded_evidence"
    assert row["evidence"][0]["superseded_by"] == "successor"


def test_guidance_withholds_on_opposing_tls_clauses_in_sibling_chunk() -> None:
    requirement = replace(
        _chunk("rfc-9325", "Implementations MUST NOT negotiate TLS version 1.0.", section="3.1.1"),
        status="final",
        superseded_by=None,
    )
    opposing = replace(
        requirement,
        id="opposing",
        start_char=125,
        text="Implementations MAY negotiate TLS version 1.0.",
    )
    (finding,) = scan_source(EXPLICIT_TLS, "source.py", ".py")
    (row,) = guidance_for_findings(_index(requirement, opposing), [finding])["findings"]
    assert row["status"] == "manual_review" and row["reason"] == "conflicting_evidence"
    assert row["evidence"][0]["id"] == requirement.id
    assert any(item["id"] == opposing.id for item in row["conflicting_evidence"])


def test_signing_guidance_withholds_on_opposing_modulus_evidence() -> None:
    requirement = replace(
        _chunk(
            "fips-186-5",
            "RSA digital signatures require a modulus greater than or equal to 2048 bits.",
            page=25,
        ),
        status="final",
        superseded_by=None,
    )
    contradicts = replace(
        requirement,
        id="contradiction",
        text="For RSA digital signatures, a modulus below 2048 bits is permitted.",
        start_char=125,
    )
    explicit, _ = scan_source(DEMO, "source.py", ".py")[-2:]
    signing = replace(explicit, metadata={"key_usage": "signing"})
    (row,) = guidance_for_findings(_index(requirement, contradicts), [signing])["findings"]
    assert row["status"] == "manual_review" and row["reason"] == "conflicting_evidence"
    assert row["conflicting_evidence"][0]["supports"][0]["level"] == "permitted"


def test_guidance_compares_local_scan_and_saved_api_findings(tmp_path: Path) -> None:
    root = tmp_path / "repository"
    root.mkdir()
    (root / "demo.py").write_text(DEMO + EXPLICIT_TLS)
    (root / "hashes.js").write_text(HASH_OPERATIONS)
    archive = tmp_path / "repository.zip"
    with ZipFile(archive, "w") as zipped:
        for source in sorted(root.iterdir()):
            zipped.write(source, source.name)

    local_report = tmp_path / "local.json"
    local_report.write_text(json.dumps(scan_path(root).to_dict()))
    api_report = tmp_path / "api.json"
    api_report.write_bytes(process_archive(archive, ApiSettings()).reports[Artifact.FINDINGS])

    tls = _chunk("rfc-9325", RFC.decode(), section="3.1.1")
    sha = _chunk(
        "sp-800-131a-r2",
        "SHA-1 is acceptable for non-digital signature applications that do not require "
        "collision resistance.",
        page=25,
    )
    rsa = _chunk(
        "fips-186-5",
        "RSA digital signatures require a modulus greater than or equal to 2048 bits.",
        page=25,
    )
    index = _index(*(replace(c, status="final", superseded_by=None) for c in (tls, sha, rsa)))
    local, public = (
        {(row["file"], row["line"]): row for row in report["findings"]}
        for report in (
            guidance_for_findings(index, load_findings(path)) for path in (local_report, api_report)
        )
    )
    assert local.keys() == public.keys()
    for line in (6, 7, 16):
        row = local["demo.py", line]
        assert row == public["demo.py", line] and row["status"] == "recommendation"
        assert row["observation"]["negotiated_version"] is None
        assert row["evidence"][0]["section_id"] == "3.1.1"

    for location in (("demo.py", 10), ("hashes.js", 4)):
        row = local[location]
        assert row == public[location] and row["reason"] == "hash_use_case_unknown"
        assert row["evidence"][0]["page_start"] == 25

    for line, operation in ((2, "hashing"), (3, "authentication")):
        before, after = local["hashes.js", line], public["hashes.js", line]
        assert before["finding_id"] == after["finding_id"]
        assert before["observation"]["operation"] == operation
        assert before == after and after["status"] == "manual_review"
        if operation == "authentication":
            assert after["evidence_status"] == "no_qualifying_evidence" and not after["evidence"]
            assert "keyed hash" in after["action"]
        else:
            assert after["reason"] == "hash_use_case_unknown"
            assert after["evidence"][0]["page_start"] == 25

    explicit, dynamic = local["demo.py", 13], local["demo.py", 14]
    assert explicit["observation"]["key_size_bits"] == 1024 and explicit["evidence"]
    assert explicit["reason"] == "rsa_usage_or_profile_unknown"
    assert dynamic["observation"]["key_size_status"] == "unresolved"
    assert dynamic["reason"] == "rsa_size_unknown" and dynamic["evidence"]
    for line in (13, 14):
        redacted = public["demo.py", line]
        assert local["demo.py", line]["finding_id"] == redacted["finding_id"]
        assert redacted["observation"]["key_size_bits"] is None
        assert redacted["observation"]["key_size_status"] == "redacted_or_unavailable"
        assert redacted["status"] == "manual_review" and redacted["reason"] == "rsa_size_unknown"
        assert redacted["evidence"] == dynamic["evidence"]
        assert "modulus length in bits" in redacted["action"]
        assert "Whether the original source specified a literal size." in redacted["unknowns"]


def test_rsa_recommendation_requires_size_after_export() -> None:
    fips = replace(
        _chunk(
            "fips-186-5",
            "RSA digital signatures require a modulus greater than or equal to 2048 bits.",
            page=25,
        ),
        status="final",
        superseded_by=None,
    )
    explicit = scan_source(DEMO.replace("key_size=1024", "key_size=1537"), "source.py", ".py")[-2]
    signing = replace(explicit, metadata={"key_usage": "signing"})
    # The public export can preserve a structured size, but cannot reconstruct a source literal.
    structured = replace(signing, metadata={**signing.metadata, "key_size_bits": 1537})
    index = _index(fips)
    source_only, retained = guidance_for_findings(index, [signing, structured])["findings"]
    redacted, public_retained = guidance_for_findings(
        index, _public_scan(ScanReport(".", [signing, structured], 1, 0, [])).findings
    )["findings"]

    assert source_only == retained == public_retained
    assert source_only["status"] == "recommendation"
    assert redacted["status"] == "manual_review" and redacted["reason"] == "rsa_size_unknown"
    assert redacted["observation"]["declared_key_usage"] == "signing"
    assert "1537" not in json.dumps(redacted)


def test_weak_cipher_and_digest_guidance_requires_applicable_evidence() -> None:
    md5 = _chunk(
        "rfc-6151",
        "MD5 is no longer acceptable where collision resistance is required.",
        section="2",
    )
    mac = _chunk(
        "rfc-6151",
        "For a new protocol design, a ciphersuite with HMAC-MD5 should not be included.",
        section="2.3",
    )
    des = _chunk(
        "rfc-4772",
        "Algorithms such as AES are available. "
        "Continue using DES only for compulsory backward compatibility.",
        section="9",
    )
    index = _index(*(replace(c, status="final", superseded_by=None) for c in (md5, mac, des)))
    js = """\
const crypto = require('crypto');
crypto.createHash('md5');
crypto.createHmac('md5', secret);
crypto.createCipheriv('des', secret, iv);
"""
    findings = scan_source(js, "src/crypto.js", ".js")
    findings += scan_source(
        """package fixture
import "crypto/des"
func setup(key []byte) { des.NewCipher(key) }
""",
        "testdata/fixture.go",
        ".go",
    )
    report = guidance_for_findings(index, findings)
    assert report == guidance_for_findings(
        index, _public_scan(ScanReport(".", findings, 2, 0, [])).findings
    )
    digest, auth, encrypt, construct = report["findings"]
    assert [(row["reason"], row["evidence"][0]["section_id"]) for row in report["findings"]] == [
        ("hash_use_case_unknown", "2"),
        ("hash_authentication_context_unknown", "2.3"),
        ("deprecated_des_encryption", "9"),
        ("des_use_case_unknown", "9"),
    ]
    assert digest["status"] == auth["status"] == construct["status"] == "manual_review"
    assert encrypt["status"] == "recommendation" and "AES" in encrypt["action"]
    stale = guidance_for_findings(_index(des), findings[2:3])["findings"][0]
    assert stale["status"] == "manual_review" and stale["reason"] == "superseded_evidence"


def test_unresolved_legacy_source_and_unrecognized_metadata_fail_closed() -> None:
    finding = scan_source(HASH_OPERATIONS, "demo.js", ".js")[0]
    unresolved = replace(
        finding,
        evidence="undecidable_call('source-credential-canary')",
        metadata={
            "evidence_format": "structural-v1",
            "source_operation": "invalid-operation-canary",
            "key_usage": "credential-canary",
            "key_size_bits": "secret-canary",
            "subject_public_key_size_bits": 1537,
            "arbitrary": {"source": "secret-canary"},
        },
    )
    (public,) = _public_scan(ScanReport(".", [unresolved], 1, 0, [])).findings
    assert public.evidence == REDACTED_SOURCE_EVIDENCE and not public.metadata
    unrelated = _chunk("rfc-9325", "TLS protocol versions.", section="3.1.1")
    (row,) = guidance_for_findings(_index(unrelated), [public])["findings"]
    assert row["reason"] == "hash_operation_unknown" and not row["evidence"]
