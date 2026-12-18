from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

REGISTRY_VERSION = "2026-12-14"
NIST_REUSE = "https://www.nist.gov/copyrights-disclaimers"
IETF_REUSE = "https://trustee.ietf.org/documents/trust-legal-provisions/tlp-5/"
HISTORICAL_REUSE = "https://www.rfc-editor.org/rfc/rfc3978#section-3.3"
HISTORICAL_TRUST_REUSE = "https://www.rfc-editor.org/rfc/rfc4748.html"


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    title: str
    publisher: str
    publication_date: str
    revision: str
    status: Literal["final", "superseded"]
    publication_type: str
    canonical_url: str
    download_url: str
    format: Literal["pdf", "txt"]
    identifier: str
    reuse_url: str
    supersedes: tuple[str, ...] = ()
    superseded_by: str | None = None
    updated_by: tuple[str, ...] = ()
    draft_successor_url: str | None = None
    errata_url: str | None = None


def _nist(
    id_: str, title: str, date: str, revision: str, path: str, file: str, **metadata
) -> Source:
    series = "FIPS" if path.startswith("fips") else "SP"
    canonical = f"https://csrc.nist.gov/pubs/{path}/final"
    directory = "FIPS" if series == "FIPS" else "SpecialPublications"
    return Source(
        id_,
        title,
        "NIST",
        date,
        revision,
        "final",
        series,
        canonical,
        f"https://nvlpubs.nist.gov/nistpubs/{directory}/{file}.pdf",
        "pdf",
        "10.6028/" + file,
        NIST_REUSE,
        **metadata,
    )


def _rfc(number: int, title: str, date: str, **metadata) -> Source:
    id_ = f"rfc-{number}"
    base = f"https://www.rfc-editor.org/rfc/rfc{number}"
    return Source(
        id_,
        title,
        "IETF",
        date,
        f"RFC {number}",
        "superseded" if metadata.get("superseded_by") else "final",
        metadata.pop("publication_type", "Proposed Standard"),
        base + ".html",
        base + ".txt",
        "txt",
        f"RFC {number}",
        {
            4055: HISTORICAL_REUSE,
            4772: "https://www.rfc-editor.org/rfc/rfc4772.html#page-28",
            5280: HISTORICAL_TRUST_REUSE,
        }.get(number, IETF_REUSE),
        errata_url=f"https://www.rfc-editor.org/errata/rfc{number}",
        **metadata,
    )


SOURCES = {
    source.id: source
    for source in (
        _nist(
            "fips-203",
            "Module-Lattice-Based Key-Encapsulation Mechanism Standard",
            "2024-08-13",
            "Original",
            "fips/203",
            "NIST.FIPS.203",
            errata_url="https://csrc.nist.gov/pubs/fips/203/final#pubs-documentation",
        ),
        _nist(
            "fips-204",
            "Module-Lattice-Based Digital Signature Standard",
            "2024-08-13",
            "Original",
            "fips/204",
            "NIST.FIPS.204",
            errata_url="https://csrc.nist.gov/pubs/fips/204/final#pubs-documentation",
        ),
        _nist(
            "fips-205",
            "Stateless Hash-Based Digital Signature Standard",
            "2024-08-13",
            "Original",
            "fips/205",
            "NIST.FIPS.205",
        ),
        _nist(
            "fips-186-5",
            "Digital Signature Standard (DSS)",
            "2023-02-03",
            "5",
            "fips/186-5",
            "NIST.FIPS.186-5",
            supersedes=("fips-186-4",),
            errata_url="https://csrc.nist.gov/pubs/fips/186-5/final#pubs-documentation",
        ),
        _nist(
            "sp-800-57-pt1-r5",
            "Recommendation for Key Management: Part 1 – General",
            "2020-05",
            "Part 1 Rev. 5",
            "sp/800/57/pt1/r5",
            "NIST.SP.800-57pt1r5",
            supersedes=("sp-800-57-pt1-r4",),
            draft_successor_url="https://csrc.nist.gov/pubs/sp/800/57/pt1/r6/ipd",
        ),
        _nist(
            "sp-800-131a-r2",
            "Transitioning the Use of Cryptographic Algorithms and Key Lengths",
            "2019-03",
            "Rev. 2",
            "sp/800/131/a/r2",
            "NIST.SP.800-131Ar2",
            supersedes=("sp-800-131a-r1",),
            draft_successor_url="https://csrc.nist.gov/pubs/sp/800/131/a/r3/ipd",
        ),
        _rfc(
            5280,
            "Internet X.509 Public Key Infrastructure Certificate and "
            "Certificate Revocation List (CRL) Profile",
            "2008-05",
            supersedes=("rfc-3280", "rfc-4325", "rfc-4630"),
            updated_by=(
                "rfc-6818",
                "rfc-8398",
                "rfc-8399",
                "rfc-9549",
                "rfc-9598",
                "rfc-9608",
                "rfc-9618",
                "rfc-9925",
                "rfc-10007",
            ),
        ),
        _rfc(
            4055,
            "Additional Algorithms and Identifiers for RSA Cryptography for use in the "
            "Internet X.509 Public Key Infrastructure Certificate and "
            "Certificate Revocation List (CRL) Profile",
            "2005-06",
            updated_by=("rfc-5756",),
        ),
        _rfc(
            4772,
            "Security Implications of Using the Data Encryption Standard (DES)",
            "2006-12",
            publication_type="Informational",
        ),
        _rfc(
            6151,
            "Updated Security Considerations for the MD5 Message-Digest and "
            "the HMAC-MD5 Algorithms",
            "2011-03",
            publication_type="Informational",
        ),
        _rfc(
            8446,
            "The Transport Layer Security (TLS) Protocol Version 1.3",
            "2018-08",
            superseded_by="rfc-9846",
            supersedes=("rfc-5077", "rfc-5246", "rfc-6961"),
        ),
        _rfc(
            9325,
            "Recommendations for Secure Use of Transport Layer Security (TLS) and "
            "Datagram Transport Layer Security (DTLS)",
            "2022-11",
            publication_type="Best Current Practice (BCP 195)",
            supersedes=("rfc-7525",),
            updated_by=("rfc-9852", "rfc-10015"),
        ),
        _rfc(
            9846,
            "The Transport Layer Security (TLS) Protocol Version 1.3",
            "2026-07",
            supersedes=("rfc-5077", "rfc-5246", "rfc-6961", "rfc-7627", "rfc-8422", "rfc-8446"),
        ),
    )
}
