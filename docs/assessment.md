# Qyphra risk assessment

Run `qyphra assess <folder-or-zip> --pretty` to review findings in migration
priority order. Use `--output assessment.json` to save the report. A scan with
recoverable errors includes those errors and the completed assessments, then
exits with status 1.

Python callers can use `ecdat.assessment.assess_path(path)` or
`ecdat.assessment.assess_report(scan_report)`. Both return an
`AssessmentReport` containing typed assessments. Use `to_dict()` for JSON
serialization. The report includes schema and policy versions. Each assessment
carries the finding ID, source location, and matching CBOM occurrence reference.
A certificate produces two assessments under the same finding ID, one for the
subject key and one for the issuer's certificate signature. Use the finding ID
and role together to identify either assessment.

## Policy 1.0

1. Take the larger of the two classical ratings as the base. Critical earns
   85 points, high 65, medium 40, low 10, and informational or unknown 0.
   The algorithm rating covers properties such as the collision weakness of
   SHA-1. The configuration rating covers evidence such as AES-ECB, a small
   RSA key, a deprecated signature hash, or a TLS version setting.
2. Add 25 points for public-key algorithms susceptible to sufficiently capable
   quantum computers. Reduced margins in symmetric encryption and hashing,
   standardized post-quantum primitives, and unknown exposure add 0 points.
3. If the classical base is at least 40 or quantum exposure adds points, add
   10 points for an observed source encryption, signing, or key-agreement
   operation. Add 5 for source key generation. Verification, decryption,
   unspecified operation directions, and certificate evidence add 0.
4. Cap the sum at 100. Scores of 85–100 are immediate, 60–84 high, 25–59
   planned, and 0–24 monitor. Equal scores sort by file, line, column, finding
   ID, then role. Confidence is reported separately and does not change rank.

Configuration checks include an RSA floor of 2048 bits for new protection
(below 1024 is critical, 1024–2047 is high), a short list of curves evaluated
against a 112-bit classical strength floor, and checks for AES key sizes and
modes. AES-ECB is high and CBC, CTR, CFB, and OFB are medium because the mode
alone provides confidentiality. GCM and CCM have a low rating for the mode,
with nonce, tag, and key management still to verify. Explicit TLS 1.0 or 1.1
settings are high, a TLS 1.2 ceiling is medium, and other recognized TLS 1.2
or 1.3 settings are low for the version check. The report keeps the negotiated
version unknown. [Key strength guidance](https://csrc.nist.gov/pubs/sp/800/57/pt1/r5/final)
[TLS guidance](https://csrc.nist.gov/pubs/sp/800/52/r2/final)

Confidence is low below scanner confidence 0.70, for unsupported algorithms,
or when an RSA or generic EC key has an unknown purpose. Otherwise it is medium
below scanner confidence 0.90 or when relevant parameters, operation direction,
or deployment evidence are missing. Other assessments have high confidence.
Confidence and recommendation prerequisites can each trigger human review.
An unknown rating contributes zero points and still warrants review.

## Recommendation examples

- **RSA or ECDSA signatures.** Plan ML-DSA or SLH-DSA. Confirm new-format
  verification before changing signing and define a legacy verification
  window where needed. [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final)
  [FIPS 205](https://csrc.nist.gov/pubs/fips/205/final)
- **ECDH or explicit key transport.** Evaluate ML-KEM in an authenticated
  protocol with peer support, key derivation, and a reviewed combiner and
  downgrade protection if using a classical/PQ hybrid. [FIPS 203](https://csrc.nist.gov/pubs/fips/203/final)
  [SP 800-227](https://csrc.nist.gov/pubs/sp/800/227/final)
- **RSA payload encryption.** Inventory legacy ciphertext and evaluate a new
  envelope. The KEM establishes a secret, a KDF derives keys, and AEAD protects
  the payload. Plan recipient authentication and ciphertext compatibility.
  [FIPS 203](https://csrc.nist.gov/pubs/fips/203/final)
  [SP 800-227](https://csrc.nist.gov/pubs/sp/800/227/final)
- **Deprecated digests and ciphers.** Evaluate SHA-256 or SHA3-256 for a
  security digest, HMAC-SHA-256 for a legacy HMAC, or AES-GCM for legacy
  payload encryption that needs confidentiality and integrity.
  [FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)
  [FIPS 202](https://csrc.nist.gov/pubs/fips/202/final)
  [SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final)

## Evidence limits

The engine uses existing scan metadata, certificate subject key sizes when
scanning directly for assessment, and unambiguous literals visible in source
excerpts. An older scan report can lack these optional parameters. Runtime
keys, cross-call associations, deployment policy, certificate trust, and data
lifetimes need separate evidence. Priorities are a triage order for review.
