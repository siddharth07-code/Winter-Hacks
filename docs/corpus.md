# Authoritative knowledge corpus

Phase 7A collects publication snapshots and citation indexes locally. The
corpus is independent of repository scanning, risk assessment, and the
application's API. Automated tests use synthetic documents and stubbed network
responses.

## Commands

```sh
uv sync --locked --extra dev
uv run qyphra corpus sources
uv run qyphra corpus ingest
uv run qyphra corpus status
uv run qyphra corpus refresh fips-203 rfc-9846
```

Use `qyphra corpus --directory PATH ingest` to override the default
`.qyphra-corpus/`. **Ingest** downloads missing source IDs and verifies cached
ones without network access. **Refresh** rechecks the specified IDs, or all
sources if none are specified. Both commands return a JSON status per source
and exit nonzero on any failure. A failed refresh leaves the last valid
manifest entry active. Rechecking identical bytes with the same registry and
parser versions leaves the manifest unchanged. **Sources** prints the registry,
and **status** prints the local manifest. Only one writer can modify a corpus
directory at a time. After an interrupted process, remove its
`.ingest.lock` only after confirming the writer has exited.

## Source selection and publication status

The registry records the publishers' status as verified on December 14, 2026.
Dates use the precision the publisher reports.

- **Post-quantum primitives.** FIPS 203, 204, and 205 are final standards
  dated August 13, 2024. They cover ML-KEM, ML-DSA, and SLH-DSA.
  The FIPS 203 and 204 registry records link to potential updates.
  [FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) ·
  [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) ·
  [FIPS 205](https://csrc.nist.gov/pubs/fips/205/final)
- **Classical signing and transition policy.** FIPS 186-5 is final, dated
  February 3, 2023, with errata tracked separately. SP 800-57 Part 1 Rev. 5
  (May 2020) and SP 800-131A Rev. 2 (March 2019) supply key-management and
  transition guidance. Their respective Rev. 6 and Rev. 3 initial public
  drafts are linked in the registry and excluded from ingestion.
  [FIPS 186-5](https://csrc.nist.gov/pubs/fips/186-5/final) ·
  [SP 800-57 Part 1 Rev. 5](https://csrc.nist.gov/pubs/sp/800/57/pt1/r5/final) ·
  [SP 800-57 Part 1 Rev. 6 draft](https://csrc.nist.gov/pubs/sp/800/57/pt1/r6/ipd) ·
  [SP 800-131A Rev. 2](https://csrc.nist.gov/pubs/sp/800/131/a/r2/final) ·
  [SP 800-131A Rev. 3 draft](https://csrc.nist.gov/pubs/sp/800/131/a/r3/ipd)
- **PKI and RSA parameters.** RFC 5280 (May 2008) and RFC 4055 (June 2005)
  were published as Proposed Standards. Their later updates are recorded
  as related RFC IDs. [RFC 5280](https://www.rfc-editor.org/info/rfc5280/) ·
  [RFC 4055](https://www.rfc-editor.org/info/rfc4055/)
- **TLS and deployment guidance.** RFC 8446 (August 2018) is retained as
  a superseded publication. RFC 9846 (July 2026), its successor, is included
  for current TLS 1.3 citations. RFC 9325 (November 2022) is BCP 195 guidance,
  with RFC 9852 and RFC 10015 recorded as updates.
  [RFC 8446](https://www.rfc-editor.org/info/rfc8446/) ·
  [RFC 9846](https://www.rfc-editor.org/info/rfc9846/) ·
  [RFC 9325](https://www.rfc-editor.org/info/rfc9325/)

## Storage, safety, and citation traceability

- The source registry pins each HTTPS download URL, expected media type, and
  document identifier. Downloads reject redirects, encoded bodies, unexpected
  types, and responses over 8 MiB. A downloader process has a 30-second wall
  deadline and each network operation has a socket timeout.
- Raw bytes, including RFC legal notices, are stored unmodified at
  `objects/<sha256>`. Duplicate bytes reuse the same object. Per-source
  JSON indexes at `documents/<source-id>/<sha256>.json` store source metadata,
  the parser version, and the source hash. The versioned manifest records each
  prior content hash, its retrieval time, index hash, and active revision.
  Indexes and manifests are published atomically. Pin a manifest version and
  preserve the raw objects to cite a particular snapshot.
- RFC indexes retain numbered section IDs and parent IDs, verbatim offsets
  into decoded UTF-8, and links to publication section anchors. Paginated
  plain-text versions carry page ranges. Unpaginated versions use section
  anchors only. The original text retains all prose, including unnumbered
  front and back matter.
- NIST PDF indexes retain publisher outline headings and hierarchy where
  available, with a numbered-heading fallback. Citations use 1-based physical
  PDF pages. Publisher page labels are kept when present. PDF extraction runs
  in a separate process with a 30-second deadline, decoder limits, a 300-page
  limit, and an extracted-text cap. PDF instructions, links, and attachments
  are never executed or followed. PDF page ranges can overlap when two
  headings share a page. Verify mathematical notation, tables, and exact
  wording against the cited page. The corpus uses text extraction and no OCR.
- Status review is curated. A refresh checks registered document bytes and
  does not discover new publications or apply errata. Related RFC updates,
  NIST errata, and draft revisions are recorded as references. Review them
  before using a base publication as current guidance.

## Reuse

NIST generally permits reuse of public information with appropriate credit,
subject to material marked as copyrighted. For RFCs, preserve the original
notices and authorship. Review the terms applicable at publication before
redistributing excerpts or modified copies. RFC 4055 and RFC 5280 date to the
RFC 3978 policy period, with its RFC 4748 update applying to RFC 5280.
The later RFCs in this registry date to the Trust Legal Provisions 5.0 period.
The repository excludes downloaded documents and extracted content by default.
[NIST reuse policy](https://www.nist.gov/copyrights-disclaimers) ·
[RFC 3978 section 3.3](https://www.rfc-editor.org/rfc/rfc3978#section-3.3) ·
[RFC 4748](https://www.rfc-editor.org/rfc/rfc4748.html) ·
[IETF Trust Legal Provisions 5.0](https://trustee.ietf.org/documents/trust-legal-provisions/tlp-5/) ·
[IETF Trust copyright FAQ](https://trustee.ietf.org/documents/trust-legal-provisions/copyright-policy-and-tlp-faq/)
