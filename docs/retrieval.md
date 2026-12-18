# Local corpus retrieval

Phase 7B reads the cached publication snapshots and citation indexes described
in the [corpus guide](corpus.md). Indexing, retrieval, and evaluation run locally.
The existing scan CLI and Phase 6 HTTP API keep their current contracts.

## Commands

```sh
uv run --locked qyphra corpus index
uv run --locked qyphra corpus search "RSASSA-PSS salt length" --method bm25
uv run --locked qyphra corpus search "protection of old TLS sessions" --method semantic
uv run --locked qyphra corpus search "ML-KEM decapsulation" --method hybrid --limit 5
uv run --locked qyphra corpus evaluate tests/fixtures/corpus-queries.json
uv run --locked qyphra scan ./repository -o scan.json
uv run --locked qyphra corpus evidence scan.json
```

The default search method is hybrid. Use `corpus --directory PATH` to select a
different corpus. Build an index again after refreshing or adding corpus
snapshots. Search detects a changed manifest and rejects a stale index.
The generated `retrieval-v1.npz` stays in the local corpus directory. Indexing
verifies the Phase 7A hashes before reading source text.

## Chunking, ranking, and provenance

- RFC chunks stay within a numbered section. PDF chunks stay on one physical
  page and split at outline headings when the extracted text locates them. A
  PDF page with an ambiguous boundary falls back to page-only citation. Chunks
  contain up to 220 whitespace-delimited words with 40 words of overlap.
- BM25 ranks the source ID, nearest heading, and chunk text together with
  `k1=1.2` and `b=0.75`. Semantic retrieval uses corpus-trained TF-IDF latent
  semantic analysis and cosine similarity. The vocabulary is capped at 3,072
  terms and the seeded projection uses up to 128 dimensions. There is no
  external model, hosted service, or model download.
- Each method keeps the best chunk per citation, so overlapping passages
  cannot occupy multiple ranks for one citation. Hybrid applies equal-weight
  Reciprocal Rank Fusion to the top 50 distinct citations from each method,
  using `1 / (60 + rank)`. The score is a rank signal.
- Every result carries the publication title, registry ID, revision, section or
  physical page, the original source SHA-256, and a citation URL. Excerpt
  offsets refer to the original decoded RFC or to the indexed text of the PDF
  page. Superseded publications carry a status and successor ID. They remain
  eligible for archival searches.

## Evaluation

The [18 curated queries](../tests/fixtures/corpus-queries.json) cover all 11
publications. Labels are exact section or physical-page citations. Where a
query has several labeled citations, retrieving one counts as partial recall.
Recall@5 averages the fraction of labeled citations found in the first five
ranks. MRR@5 averages the reciprocal rank of the first labeled citation, with
zero for a complete miss. The evaluation command emits per-query hits and misses
for each method.

The December 14, 2026 run indexed 2,335 chunks from the 11 cached publications.

- **BM25:** Recall@5 **0.8611**, MRR@5 **0.8519**. The hedged ML-DSA query found
  FIPS 204 page 27 and missed the labeled continuation on page 28.
- **Semantic:** Recall@5 **0.7778**, MRR@5 **0.5759**. The TLS successor query
  ranked archived RFC 8446 Appendix D first and missed RFC 9846 §1.2.
- **Hybrid:** Recall@5 **0.8611**, MRR@5 **0.7546**. The CA usage query found
  Basic Constraints in RFC 5280 §4.2.1.9 and missed Key Usage in §4.2.1.3.

These scores describe a small set of curated questions, and relevant alternate
pages may be unlabeled. LSA captures patterns of term co-occurrence and has no
representation for terms outside its vocabulary. PDF layout, wrapped tables,
and unlabeled continuation pages can affect results. Exact text and publication
status should be checked against the source before using a result as guidance.

### RFC 9325 forward-secrecy diagnosis

The cached source at SHA-256
`e3475381d056bde1eed65252954cce68250168454387f6799b38660806f215bc`
contains §7.3, “Forward Secrecy.” It describes an attacker recording encrypted
conversations, later obtaining long-term keys, and being unable to recover
past session keys when forward secrecy applies. Both indexed chunks, at
decoded offsets 56,359 and 57,563, retain the section heading and canonical
anchor. The existing benchmark citation is correct.
[RFC 9325 §7.3](https://www.rfc-editor.org/rfc/rfc9325.html#section-7.3)

| Query | BM25 rank | Semantic rank | Hybrid rank |
| --- | ---: | ---: | ---: |
| How should TLS deployments limit exposure of past sessions if a server key is stolen later? | 29 | 120 | 52 |
| TLS forward secrecy long-term key compromise session keys | 1 | 1 | 1 |

For the paraphrase, BM25 ranked TLS session resumption first. That section
shares terms about sessions, servers and keys, and refers readers to §7.3.
Semantic and hybrid ranked the TLS 1.3 0-RTT compatibility appendix first.
Only BM25 contributed the expected citation to RRF because the semantic
rank fell below the 50-citation fusion cutoff. The terminology probe used the
same index and rankers. The benchmark query, label and scores are unchanged.
[RFC 9325 §3.4](https://www.rfc-editor.org/rfc/rfc9325.html#section-3.4),
[RFC 8446 Appendix D.3](https://www.rfc-editor.org/rfc/rfc8446.html#appendix-D.3)

## Standards evidence for existing findings

`corpus evidence` reads a version 1.0 scan report or API findings response
saved as JSON (up to 16 MiB and 12,000 findings). The command uses the existing
local index and preserves input finding order. It builds deterministic
queries from the configured TLS version, weak hash and operation, or explicit
RSA key size and operation. It uses BM25 by default and accepts
`--method semantic` or `--method hybrid`. Use `--limit` to set the maximum
number of qualified citations per finding (default 5, range 1–50).

Each row retains the finding ID, file, line and column. Matched results carry
the supporting excerpt, citation URL, publication, revision, section or
physical page, source SHA-256, and publication status and successor ID.
`retrieval_rank` is the raw rank among distinct citations. `evidence_rank`
is the position after qualification. A second chunk from the same citation
can supply the excerpt when the top chunk lacks the applicable clause.

- TLS evidence covers explicit SSL/TLS protocol-version guidance for TLS
  1.0–1.3. The configured value and setting accompany the result. Negotiation
  remains unknown. DTLS passages do not qualify for a TLS finding.
- Weak-hash evidence covers unkeyed SHA-1 and MD5 and HMAC-MD5. The
  SHA-1 passage keeps the NIST collision-resistance caveat. RFC 6151
  separates unkeyed MD5 (§2) from HMAC-MD5 in new protocol designs (§2.3).
  Keyed SHA-1 remains a manual check without a qualifying citation.
- Single DES uses RFC 4772 §9 for algorithm weakness and compatibility
  context. DES and triple DES remain separate.
- RSA evidence distinguishes signature, key-establishment and general
  strength guidance. Unknown or redacted modulus lengths can still receive
  applicable reference material while the reviewer verifies the size and use.
  Issuer key sizes remain outside this lookup.

The qualifier checks the top 50 ranked citations against a narrow set of
publication and passage rules. Supported findings without a qualifying
passage, or with missing required parameters, return
`no_qualifying_evidence` and a reason. Findings outside the lookup scope
return `unsupported`. These statuses describe the available evidence. Review
the full cited guidance and its scope before making a policy determination.
Wrapped PDF text, the ranking cutoff, and uncached publications can limit
coverage.

To add the two Informational RFCs to a pre-existing corpus, run
`qyphra corpus ingest rfc-6151 rfc-4772` and `qyphra corpus index`.
The refreshed local index has 13 publications and 2,405 chunks. In a
seven-finding CLI comparison, six local and public results matched exactly.
Redacted RSA retained its scoped citations and moved to manual modulus-length
verification. The first qualified citation ranked first in BM25 for unkeyed
MD5, HMAC-MD5, unkeyed SHA-1, DES encryption and obsolete TLS in this fixture.
Keyed SHA-1 had no qualifying citation.

### Scanner-finding evaluation

The [synthetic Python input](../tests/test_finding_evidence.py) was scanned
with the existing CLI and evaluated against all 11 cached publications. Raw
citation ranks are shown as BM25 / semantic / hybrid. PDF page numbers are
physical pages.

| Finding | Expected citation | Raw citation ranks | Qualified position |
| --- | --- | --- | --- |
| TLS 1.0 minimum | RFC 9325 §3.1.1 | 1 / 7 / 4 | 1 |
| TLS 1.1 maximum | RFC 9325 §3.1.1 | 2 / 4 / 3 | 1 |
| TLS 1.2 minimum | RFC 9325 §3.1.1 | 1 / 1 / 1 | 1 |
| TLS 1.3 maximum | RFC 9325 §3.1.1 | 1 / 1 / 1 | 1 |
| Unkeyed SHA-1 | SP 800-131A Rev. 2 p. 25 | 1 / 1 / 1 | 1 |
| Unkeyed MD5 | No qualifying cached passage | — | No qualifying evidence |
| SHA-256 | Outside lookup scope | — | Unsupported |
| RSA 1024-bit key generation | SP 800-131A Rev. 2 p. 15; FIPS 186-5 p. 25; SP 800-57 Part 1 Rev. 5 p. 67 | 1 / 1 / 1; 2 / 2 / 2; 6 / 10 / 7 | 1, 2, 4 |
| RSA key generation with a dynamic size | Explicit size unavailable | — | No qualifying evidence |

All expected citations appeared in qualified output. In raw ranking, the RSA
strength table was outside the top five for all methods, and semantic search
placed the TLS 1.0 citation seventh. For TLS 1.1, the BM25 leader was the DTLS
section, which qualification excluded. The SHA-1 status table on physical page
24 lacks the caveat included on page 25, so qualification used page 25. The
indexed MD5 mentions did not establish policy for the unkeyed digest finding.
[RFC 9325 §3.1.1](https://www.rfc-editor.org/rfc/rfc9325.html#section-3.1.1),
[SP 800-131A Rev. 2](https://doi.org/10.6028/NIST.SP.800-131Ar2),
[FIPS 186-5](https://doi.org/10.6028/NIST.FIPS.186-5),
[SP 800-57 Part 1 Rev. 5](https://doi.org/10.6028/NIST.SP.800-57pt1r5)

## Finding-level guidance

```sh
uv run --locked qyphra corpus guidance scan.json
```

Phase 7D accepts the same local scan and saved API findings JSON as
`corpus evidence`. It uses BM25 and evaluates every qualified citation in
the 50-citation search window. Each JSON row preserves the finding location
and citation provenance. It records the scanner observation, what the cited
passage supports, its level of obligation, the recommended action or manual
check, and facts that remain unknown. The command preserves finding order.

- TLS guidance distinguishes minimums, maximums, explicit protocol selectors,
  and enabled protocol entries. For TLS 1.0 or 1.1, a current prohibition on
  negotiation can support changing an observed legacy setting. For TLS 1.2
  and 1.3, support requirements and preferences prompt checks of the
  effective configuration and peer interoperability. Negotiated versions
  remain unknown.
- Unkeyed SHA-1 and MD5 findings prompt review of the digest's purpose.
  HMAC-MD5 prompts review of the authentication protocol and legacy
  compatibility. The scanner's algorithm severity and the guidance outcome
  are separate.
- Single DES encryption can warrant a replacement recommendation. Generic
  cipher construction and decryption prompt a check of the actual use and
  data compatibility before changes.
- RSA guidance distinguishes explicit sizes from unresolved sizes and size
  data unavailable in redacted exports. The FIPS 186-5 minimum can support a
  conditional change when signing use is established. A generic generation
  call, verification finding, or certificate subject size leaves the
  applicable use or policy to be reviewed. Certificate subject sizes say
  nothing about issuer key sizes.

Missing, unsupported, superseded-only, or conflicting evidence routes to
`manual_review`. Conflict checks detect specific opposing TLS version and
RSA signing-size clauses within returned citations, including sibling
chunks. They do not resolve all conflicts across standards, updates, or
deployment policies. Applying the reported action still requires checking
effective settings and the scope of the standard. The output makes no
compliance determination.

### Cached-corpus smoke run

The [offline scanner fixtures](../tests/test_finding_evidence.py) produced ten
findings when run against the 11 cached publications. The CLI report and a
saved redacted findings response each produced three recommendations and
seven manual reviews. Repeating the CLI run produced identical JSON.

| Observed | Outcome |
| --- | --- |
| TLS 1.0 minimum | Raise the minimum and check peer compatibility. RFC 9325 says implementations MUST NOT negotiate TLS 1.0. |
| TLS 1.1 maximum | Replace the legacy range. RFC 9325 says implementations MUST NOT negotiate TLS 1.1. |
| Explicit TLS 1.0 selector | Replace the selector and verify the enabled versions. |
| TLS 1.2 minimum; TLS 1.3 maximum | Review effective support and version limits. The cited passage says implementations MUST support TLS 1.2 and SHOULD support TLS 1.3, which MUST be preferred if implemented. |
| Unkeyed SHA-1; unkeyed MD5; SHA-256 | Review digest use for SHA-1. The MD5 lookup had no qualifying passage. SHA-256 was outside scope. |
| RSA 1024-bit generation; dynamic RSA size | Review use and policy for the explicit 1024-bit key. Resolve the dynamic size before judging it. Both sizes were unavailable in the redacted response. |

Offline tests additionally cover signing-specific guidance with explicit
size and use metadata, and withholding when cited passages are superseded
or contain opposing clauses.
[RFC 9325 §3.1.1](https://www.rfc-editor.org/rfc/rfc9325.html#section-3.1.1),
[SP 800-131A Rev. 2](https://doi.org/10.6028/NIST.SP.800-131Ar2),
[FIPS 186-5](https://doi.org/10.6028/NIST.FIPS.186-5)

### Local and API guidance parity

Phase 7E scanned the same Python and JavaScript fixtures as a directory
through the CLI and as a ZIP through the API worker. The saved findings
response was processed with the same local index. Nine of 13 guidance rows
were identical, including locations, observations, evidence, and decisions.
The other four differed because the API export removes source excerpts.

| Finding | Local scan report | Saved API findings response |
| --- | --- | --- |
| Obsolete TLS minimum, maximum, and explicit selector | Each setting kept its own observation and recommendation. RFC 9325 §3.1.1 supplied the applicable prohibition. Negotiated versions were unknown. | Identical. TLS settings and versions survive as structured metadata. |
| Python SHA-1 and Web Crypto SHA-1 digest | Observed hashing. SP 800-131A Rev. 2, physical p. 25. Manual review for unknown digest purpose. | Identical. The reported operation still establishes hashing. |
| JavaScript SHA-1 createHash | Observed hashing. Same NIST citation and unknown-purpose review. | Operation unknown. No citation. Review the source to distinguish hashing from keyed authentication. |
| JavaScript SHA-1 createHmac | Observed authentication. No qualified citation. Manual review because the lookup does not cover keyed hashing. | Operation unknown. No citation. Review the source to distinguish hashing from keyed authentication. |
| RSA generation with a literal 1024-bit size | Explicit size. Cited NIST signature and strength guidance. Review the key's intended use. | Size unknown and no size-specific citation. Verify the modulus length in bits in an authorized local scan or key inventory. |
| RSA generation with a dynamic size | Unresolved size. No citation or recommendation. Verify the effective modulus length. | Same review reason. The export cannot establish whether the source used a literal or dynamic size. |

An offline signing fixture also verifies that redacting the only copy of a
literal size withdraws the recommendation without echoing the value. When
the same explicit size survives in structured metadata, guidance remains
identical.

### Workspace verification and UI notes

The Findings workspace requests guidance when a finding's **Standards
guidance** disclosure is opened. The API passes the stored public finding
to the same engine as `qyphra corpus guidance` and returns that finding's
row. Use a saved API findings response when reproducing the workspace
result with the CLI. A private local scan may retain additional source
context.

The browser regression matches the full guidance rows for obsolete TLS
minimum, maximum, and explicit protocol settings and for a redacted RSA
modulus size. It also checks the visible citations, review reasons, unknown
negotiated protocol, retry after a connection failure, and empty findings.
A separate run points the real API at an unavailable corpus. Findings stay
visible and the guidance disclosure offers a retry.

For the UI pass, guidance currently expands inside the finding's source
column. Long excerpts can make that row tall, especially on mobile, and
citations require opening a second disclosure to see the excerpt and hash.
The reason label uses the engine's reason code with spaces. These are
presentation observations for the separate UI pass.
