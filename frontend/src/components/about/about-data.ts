export interface ThreatHorizonStage {
  id: string;
  index: string;
  label: string;
  window: string;
  headline: string;
  summary: string;
  mechanics: string;
  evidenceNote: string;
  exposureLevel: "elevated" | "critical" | "actionable";
}

export interface NistStandardSpec {
  fips: string;
  algorithm: string;
  role: string;
  published: string;
  replaces: string;
  url: string;
}

export interface AudiencePerspective {
  id: "security" | "developers" | "auditors" | "architects";
  role: string;
  question: string;
  focus: string;
  deliverableTitle: string;
  deliverableSummary: string;
  fields: { label: string; value: string }[];
  href: string;
  actionLabel: string;
}

export interface PipelineBeat {
  id: "discover" | "assess" | "evolve";
  step: string;
  title: string;
  subtitle: string;
  summary: string;
  capabilities: string[];
  specimenTitle: string;
  specimenLines: { code: string; highlight?: "champagne" | "emerald" | "warning" }[];
}

export type ServiceReadiness = "operational" | "planned";

export interface AwsServiceNode {
  id: string;
  name: string;
  shortName: string;
  domain: string;
  domainId: string;
  readiness: ServiceReadiness;
  readinessLabel: string;
  roleSummary: string;
  implementationNote: string;
  boundaryDetail: string;
  angleDeg: number;
  ring: "inner" | "outer";
}

export interface LifecycleFlowStep {
  id: string;
  index: string;
  title: string;
  summary: string;
  serviceIds: string[];
}

export const THREAT_HORIZONS: ThreatHorizonStage[] = [
  {
    id: "captured",
    index: "01",
    label: "Captured Today",
    window: "Archive & Transit Exposure",
    headline: "Harvest now, decrypt later turns present-day traffic into future plaintext.",
    summary:
      "Encrypted TLS handshakes, backup envelopes, and long-lived identity payloads intercepted today can be archived cleanly until cryptographically relevant quantum hardware matures.",
    mechanics:
      "Static repositories using non-ephemeral key exchange, legacy key transport, or deprecated ciphers create silent historical exposure years before a cutover date.",
    evidenceNote:
      "Grounded in Qyphra's verified IETF RFC 9325 §7.3 forward-secrecy index: session secrecy depends on key-establishment choices locked into source today.",
    exposureLevel: "elevated",
  },
  {
    id: "shor",
    index: "02",
    label: "Shor's Horizon",
    window: "Mathematical Asymmetric Break",
    headline: "Peter Shor's 1994 algorithm undermines factoring and discrete logarithms.",
    summary:
      "Fault-tolerant quantum computers execute period-finding exponentially faster than classical sieves, collapsing integer factorization (RSA) and discrete-log groups (DSA, ECDSA, ECDH).",
    mechanics:
      "Meanwhile, Grover-style quadratic search narrows effective margins on legacy hashes and symmetric widths, requiring modern parameter verification (AES-GCM, SHA-256, SHA3-256).",
    evidenceNote:
      "Qyphra flags RSA, DSA, ECDSA, ECDH, and generic EC primitives with deterministic quantum_vulnerable classification in Policy 1.0.",
    exposureLevel: "critical",
  },
  {
    id: "runway",
    index: "03",
    label: "Transition Runway",
    window: "Multi-Year Code Migration",
    headline: "Cryptographic inventory precedes every algorithm replacement.",
    summary:
      "Teams cannot swap TLS stacks, signing keys, or key-encapsulation paths overnight when primitives sit across five languages, transitive manifests, and X.509 certificates.",
    mechanics:
      "Every codebase must map call sites, measure structural blast radius across internal imports, and export verifiable CycloneDX bills of materials before upgrading dependencies.",
    evidenceNote:
      "NIST finalized FIPS 203 (ML-KEM), FIPS 204 (ML-DSA), and FIPS 205 (SLH-DSA) on August 13, 2024 as concrete migration destinations.",
    exposureLevel: "actionable",
  },
];

export const PRINCE_COMMENTARY = {
  quote:
    "Do not ignore this. Do not underestimate it. Yes, we were briefed on something. Yes, it's a big deal. No, we can't give you all the details yet. But it is urgent to move encrypted systems to post-quantum (maybe more appropriately called post-AI) standards.",
  author: "Matthew Prince",
  handle: "@eastdakota",
  title: "CEO, Cloudflare",
  date: "December 3, 2026",
  jointStatementPrefix: "Joint statement from Amazon, Anthropic, Apple, Cloudflare, Google, Microsoft, OpenAI, Oracle, and SpaceX on transition to post-quantum cryptography:",
  jointStatementQuote:
    "We strongly support the guidance issued by the U.S. government urging organizations to move to the algorithms in the National Institute of Standards and Technology...",
};

export const NIST_STANDARDS: NistStandardSpec[] = [
  {
    fips: "FIPS 203",
    algorithm: "ML-KEM",
    role: "Module-Lattice-Based Key-Encapsulation Mechanism",
    published: "Final · Aug 13, 2024",
    replaces: "Replaces classical public-key key establishment (ECDH / RSA transport)",
    url: "https://csrc.nist.gov/pubs/fips/203/final",
  },
  {
    fips: "FIPS 204",
    algorithm: "ML-DSA",
    role: "Module-Lattice-Based Digital Signature Standard",
    published: "Final · Aug 13, 2024",
    replaces: "Primary replacement for classical signatures (ECDSA / RSA / DSA)",
    url: "https://csrc.nist.gov/pubs/fips/204/final",
  },
  {
    fips: "FIPS 205",
    algorithm: "SLH-DSA",
    role: "Stateless Hash-Based Digital Signature Standard",
    published: "Final · Aug 13, 2024",
    replaces: "Hash-based signature diversity path anchored on SHA-2 / SHAKE",
    url: "https://csrc.nist.gov/pubs/fips/205/final",
  },
];

export const CORPUS_FACTS = {
  publications: 11,
  chunks: 2335,
  verifiedDate: "December 14, 2026",
  note: "Includes NIST FIPS 186-5, FIPS 203, FIPS 204, FIPS 205, SP 800-57 Pt 1 Rev 5, SP 800-131A Rev 2, and IETF RFC 4055, RFC 5280, RFC 8446, RFC 9325, RFC 9846 indexed locally with SHA-256 checksums.",
};

export const AUDIENCE_PERSPECTIVES: AudiencePerspective[] = [
  {
    id: "security",
    role: "Security teams",
    question: "Where are we exposed?",
    focus: "Enterprise posture & quantum blast radius",
    deliverableTitle: "Unified Risk Triage Across Repositories",
    deliverableSummary:
      "Rank every asymmetric, hash, symmetric, TLS, and certificate finding under deterministic Policy 1.0 scoring (Immediate 85+, High 60+, Planned 25+, Monitor 0 to 24) rather than chasing undifferentiated scanner alerts.",
    fields: [
      { label: "Quantum Weight", value: "+25 priority points for Shor-susceptible asymmetric primitives" },
      { label: "Operation Context", value: "+10 when active encryption, signing, or key agreement is observed" },
      { label: "Test Hygiene", value: "Test & fixture paths stay labeled without hiding production risk" },
    ],
    href: "/workspace/sample",
    actionLabel: "Inspect sample audit",
  },
  {
    id: "developers",
    role: "Developers",
    question: "Which line needs a fix?",
    focus: "Static AST & Tree-sitter call-site accuracy",
    deliverableTitle: "Exact File, Line, and Column Provenance",
    deliverableSummary:
      "Every finding maps back to Python AST nodes or Tree-sitter syntax trees across JavaScript, TypeScript, Java, and Go, displaying redacted structural evidence and concrete parameter gaps without executing untrusted code.",
    fields: [
      { label: "Languages", value: "Python, JavaScript, TypeScript, Java, Go plus dependency manifests" },
      { label: "Protocol Checks", value: "Flags explicit TLS 1.0/1.1 settings and TLS 1.2 ceilings in code" },
      { label: "Zero Execution", value: "Static archive scan rejects symlinks, path traversal, and encrypted ZIPs" },
    ],
    href: "/workspace/new",
    actionLabel: "Scan a repository",
  },
  {
    id: "auditors",
    role: "Auditors",
    question: "What evidence supports the finding?",
    focus: "Standards traceability & CycloneDX proof",
    deliverableTitle: "Verifiable Citations and CycloneDX 1.6 CBOM",
    deliverableSummary:
      "Guidance attaches exact NIST/IETF section or physical PDF page citations backed by cached SHA-256 source digests, while exporting portable CycloneDX 1.6 Cryptographic Bills of Materials for compliance records.",
    fields: [
      { label: "Artifact Standard", value: "CycloneDX 1.6 JSON with cryptographic-asset component occurrences" },
      { label: "Corpus Retrieval", value: "Hybrid BM25 + TF-IDF LSA search over 11 verified standards" },
      { label: "Boundary Clarity", value: "Separates confirmed findings from items requiring manual review" },
    ],
    href: "/workspace/sample",
    actionLabel: "Review cited findings",
  },
  {
    id: "architects",
    role: "Architects",
    question: "What should we migrate first?",
    focus: "Structural dependencies & cutover ordering",
    deliverableTitle: "DAG Component Ordering & Impact Analysis",
    deliverableSummary:
      "Qyphra contracts internal imports into strongly connected components to schedule shared foundations before dependent callers, distinguishing confirmed 1.0 links from inferred 0.65 and unresolved 0.0 boundaries.",
    fields: [
      { label: "Ordering Guarantee", value: "Dependencies appear before importers using NetworkX SCC condensation" },
      { label: "Target Primitives", value: "Plans ML-KEM (FIPS 203), ML-DSA (FIPS 204), and SLH-DSA (FIPS 205)" },
      { label: "Honest Limits", value: "Runtime impact remains explicitly marked unknown from static source alone" },
    ],
    href: "/workspace/sample/dependencies",
    actionLabel: "Open dependency view",
  },
];

export const PIPELINE_BEATS: PipelineBeat[] = [
  {
    id: "discover",
    step: "01",
    title: "Discover what is hidden.",
    subtitle: "Multi-language static extraction without running a line of untrusted code.",
    summary:
      "Upload a repository archive up to 100 MiB or scan a directory locally. Qyphra parses Python through stdlib AST and JavaScript, TypeScript, Java, and Go through Tree-sitter, alongside X.509 certificates (PEM and DER), explicit TLS settings, and Python or Node package manifests.",
    capabilities: [
      "Streaming ZIP staging rejects path traversal, symlinks, encrypted members, and extraction bombs",
      "Separates X.509 subject keys from issuer signature algorithms with independent strength checks",
      "Surfaces cryptographic packages declared in pyproject.toml, requirements.txt, and package.json",
    ],
    specimenTitle: "discovery.parsers · AST & Tree-sitter",
    specimenLines: [
      { code: "languages   : Python | JS | TS | Java | Go", highlight: "champagne" },
      { code: "artifacts   : PEM / DER X.509 + TLS config" },
      { code: "manifests   : pyproject.toml, requirements.txt, package.json" },
      { code: "redaction   : call_site(algorithm, [redacted])", highlight: "emerald" },
    ],
  },
  {
    id: "assess",
    step: "02",
    title: "Assess what matters.",
    subtitle: "Deterministic Policy 1.0 scoring paired with structural dependency intelligence.",
    summary:
      "Each finding is scored deterministically from 0 to 100 using classical severity, quantum susceptibility, and active operation context. Static import edges resolve into a directed dependency graph with confirmed (1.0), inferred (0.65), and unresolved (0.0) confidence grades.",
    capabilities: [
      "Maps immediate (85+), high (60+), planned (25+), and monitor (0 to 24) remediation tiers",
      "Retrieves verbatim NIST & IETF citations from 2,335 offline indexed corpus chunks",
      "Never claims runtime call-chain knowledge that cannot be proven statically",
    ],
    specimenTitle: "policy.1_0 + graph.scc · Risk & Blast Radius",
    specimenLines: [
      { code: "score       = min(100, classical + quantum(+25) + operation(+10))", highlight: "champagne" },
      { code: "edges       : imports, defined_in, contains_operation, assessed_by" },
      { code: "confidence  : confirmed=1.0  inferred=0.65  unresolved=0.0", highlight: "warning" },
      { code: "citations   : FIPS 203/204/205 · SP 800-57r5 · RFC 9325", highlight: "emerald" },
    ],
  },
  {
    id: "evolve",
    step: "03",
    title: "Evolve with what comes next.",
    subtitle: "Standards-backed migration plans and CycloneDX 1.6 CBOM evidence.",
    summary:
      "Export a standards-compliant CycloneDX 1.6 Cryptographic Bill of Materials with occurrence-level provenance and machine-readable migration properties, guiding upgrades toward ML-KEM, ML-DSA, SLH-DSA, AES-GCM, SHA-256, and TLS 1.3.",
    capabilities: [
      "Schedules shared crypto modules before upstream importers using SCC DAG order",
      "Highlights hybrid combiner, verification-before-signing, and key-rotation prerequisites",
      "Produces portable CycloneDX 1.6 JSON ready for downstream audit and security workflows",
    ],
    specimenTitle: "cbom.cyclonedx-1.6 · Portable Record",
    specimenLines: [
      { code: '{ "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,', highlight: "champagne" },
      { code: '  "components": [{ "type": "cryptographic-asset", "name": "SHA-256" }],' },
      { code: '  "dependencies": [{ "ref": "application/qyphra-upload",', highlight: "emerald" },
      { code: '    "dependsOn": ["crypto/algorithm/sha-256"] }] }' },
    ],
  },
];

export const AWS_SERVICES: AwsServiceNode[] = [
  {
    id: "amplify",
    name: "AWS Amplify Hosting",
    shortName: "Amplify",
    domain: "Edge & Interface",
    domainId: "edge",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Frontend Next.js hosting & TLS origin",
    implementationNote:
      "Serves the Next.js frontend over HTTPS. The API controls which origins may call it through CORS.",
    boundaryDetail: "Browser holds only a short-lived memory access token; session cookies stay HttpOnly.",
    angleDeg: -90,
    ring: "outer",
  },
  {
    id: "cognito",
    name: "Amazon Cognito",
    shortName: "Cognito",
    domain: "Identity & Access",
    domainId: "identity",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "User authentication & JWT ownership",
    implementationNote:
      "Regional user pool in us-east-1 verified server-side via Next.js /api/auth/* routes and validated by FastAPI on every request.",
    boundaryDetail: "Ownership and S3 prefix hashing derive exclusively from verified Cognito sub claims.",
    angleDeg: -64,
    ring: "inner",
  },
  {
    id: "iam",
    name: "AWS IAM",
    shortName: "IAM",
    domain: "Identity & Access",
    domainId: "identity",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Instance role & temporary credentials",
    implementationNote:
      "Attaches temporary STS credentials via the EC2 QyphraScanArtifactsBackend instance profile across S3, DynamoDB, SQS, and CloudWatch.",
    boundaryDetail: "The runtime uses temporary credentials from the instance role to access AWS services.",
    angleDeg: -36,
    ring: "outer",
  },
  {
    id: "eip",
    name: "Elastic IP",
    shortName: "Elastic IP",
    domain: "Ingress & Compute",
    domainId: "compute",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Fixed IPv4 & TLS 1.2/1.3 ingress",
    implementationNote:
      "Provides a stable public IPv4 address for the Nginx entry point, where TLS terminates.",
    boundaryDetail: "Strict QYPHRA_API_ALLOWED_HOSTS checks reject unknown Host headers and keeps Uvicorn internal.",
    angleDeg: 18,
    ring: "outer",
  },
  {
    id: "ec2",
    name: "Amazon EC2",
    shortName: "EC2",
    domain: "Ingress & Compute",
    domainId: "compute",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "FastAPI API & static worker processes",
    implementationNote:
      "Hosts systemd-supervised qyphra-api.service and qyphra-worker.service on Amazon Linux 2023 running Python AST, Tree-sitter, NetworkX, and CBOM engines.",
    boundaryDetail: "Nginx streams uploads up to 100 MiB directly to FastAPI with SIGTERM graceful shutdown.",
    angleDeg: -8,
    ring: "inner",
  },
  {
    id: "sqs",
    name: "Amazon SQS",
    shortName: "SQS + DLQ",
    domain: "Asynchronous Processing",
    domainId: "async",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Decoupled job queue & dead-letter queue",
    implementationNote:
      "Standard queue qyphra-scan-jobs uses 20s long polling, 900s visibility timeout with heartbeat extension, 3-receive max, and bounded qyphra-scan-dlq recovery.",
    boundaryDetail: "Messages carry only minimal identifiers (scan_id, user_id, archive_sha256): never source ZIPs or tokens.",
    angleDeg: 44,
    ring: "inner",
  },
  {
    id: "s3",
    name: "Amazon S3",
    shortName: "S3",
    domain: "Artifacts & State",
    domainId: "storage",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Private staging & immutable reports",
    implementationNote:
      "Private versioned bucket stores staged source.zip ephemerally with SSE-S3 and publishes attempt-scoped reports.bin artifacts under hashed user prefixes.",
    boundaryDetail: "Version-aware cleanup deletes all staged source.zip versions after terminal completion; zero public S3 URLs.",
    angleDeg: 102,
    ring: "inner",
  },
  {
    id: "dynamodb",
    name: "Amazon DynamoDB",
    shortName: "DynamoDB",
    domain: "Artifacts & State",
    domainId: "storage",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Conditional lease state & audit index",
    implementationNote:
      "The on-demand qyphra-scans table uses user_id and scan_id as keys. Conditional writes check the current lease token before committing scan results. Terminal records can carry an optional expires_at value.",
    boundaryDetail: "Delayed redeliveries cannot overwrite completed scans or expose uncommitted attempt keys.",
    angleDeg: 72,
    ring: "outer",
  },
  {
    id: "cloudwatch",
    name: "Amazon CloudWatch",
    shortName: "CloudWatch",
    domain: "Observability",
    domainId: "observability",
    readiness: "operational",
    readinessLabel: "Operational",
    roleSummary: "Service logs & host telemetry",
    implementationNote:
      "The CloudWatch Agent ships host metrics and service logs for monitoring the EC2 runtime.",
    boundaryDetail: "Operational telemetry covers the host, ingress, API, and worker processes.",
    angleDeg: 156,
    ring: "inner",
  },
  {
    id: "bedrock",
    name: "Amazon Bedrock",
    shortName: "Bedrock",
    domain: "Planned Intelligence",
    domainId: "intelligence",
    readiness: "planned",
    readinessLabel: "Planned roadmap",
    roleSummary: "AI-assisted migration synthesis",
    implementationNote:
      "Planned architecture integration for contextual refactoring synthesis grounded directly on deterministic findings and retrieved NIST citations.",
    boundaryDetail: "Current release uses deterministic Policy 1.0 rules + local 11-publication BM25/LSA retrieval.",
    angleDeg: 182,
    ring: "outer",
  },
  {
    id: "kms",
    name: "AWS KMS",
    shortName: "KMS",
    domain: "Planned Key Control",
    domainId: "security",
    readiness: "planned",
    readinessLabel: "Planned roadmap",
    roleSummary: "Customer-managed key envelopes",
    implementationNote:
      "Planned envelope encryption policy upgrade via customer-managed KMS keys across S3 scan artifacts, SQS queues, and DynamoDB records.",
    boundaryDetail: "Current deployment uses AWS-managed SSE-S3 (AES256) and SSE-SQS server-side encryption.",
    angleDeg: 128,
    ring: "outer",
  },
  {
    id: "secrets-manager",
    name: "AWS Secrets Manager",
    shortName: "Secrets Manager",
    domain: "Planned Key Control",
    domainId: "security",
    readiness: "planned",
    readinessLabel: "Planned roadmap",
    roleSummary: "Centralized secrets lifecycle",
    implementationNote:
      "Planned secret storage and automated rotation when future external integrations require managed service credentials.",
    boundaryDetail: "Current Cognito client is public (no client secret); EC2 uses IAM instance profile credentials.",
    angleDeg: -142,
    ring: "outer",
  },
  {
    id: "cloudtrail",
    name: "AWS CloudTrail",
    shortName: "CloudTrail",
    domain: "Planned Accountability",
    domainId: "observability",
    readiness: "planned",
    readinessLabel: "Planned roadmap",
    roleSummary: "Infrastructure API audit ledger",
    implementationNote:
      "Planned governance trail for auditing AWS API calls across storage, messaging, and identity services.",
    boundaryDetail: "Targeted governance complement alongside active CloudWatch operational logs.",
    angleDeg: -116,
    ring: "inner",
  },
];

export const LIFECYCLE_STEPS: LifecycleFlowStep[] = [
  {
    id: "all",
    index: "00",
    title: "Full Architecture",
    summary: "All 13 services from the launch film and production infrastructure, distinguishing operational paths from planned capabilities.",
    serviceIds: AWS_SERVICES.map((service) => service.id),
  },
  {
    id: "auth",
    index: "01",
    title: "Authenticate & Upload",
    summary: "The Amplify-hosted frontend signs users in through Cognito. Nginx receives the ZIP through the Elastic IP and forwards it to FastAPI, which verifies the token before accepting the scan.",
    serviceIds: ["amplify", "cognito", "eip", "ec2", "iam"],
  },
  {
    id: "stage",
    index: "02",
    title: "Stage & Queue",
    summary: "FastAPI stages source.zip in private S3, records the queued job in DynamoDB, and sends identifiers and the archive checksum to SQS.",
    serviceIds: ["ec2", "s3", "dynamodb", "sqs"],
  },
  {
    id: "analyze",
    index: "03",
    title: "Lease & Analyze",
    summary: "The SQS worker acquires a conditional DynamoDB lease_token, extends visibility via heartbeats, and executes static AST and Tree-sitter analysis on EC2.",
    serviceIds: ["sqs", "dynamodb", "ec2", "s3", "iam"],
  },
  {
    id: "persist",
    index: "04",
    title: "Commit & Cleanup",
    summary: "The worker writes reports.bin to an attempt-specific S3 key, then conditionally commits that key and the terminal status to DynamoDB. The lease check prevents an older worker from replacing the winning result.",
    serviceIds: ["s3", "dynamodb", "sqs", "ec2", "cloudwatch"],
  },
  {
    id: "roadmap",
    index: "05",
    title: "Planned Security & AI",
    summary: "Next-phase integrations reserve Bedrock for contextual synthesis, KMS CMKs and Secrets Manager for key custody, and CloudTrail for control-plane audits.",
    serviceIds: ["bedrock", "kms", "secrets-manager", "cloudtrail"],
  },
];
