import type { Assessment } from "@/lib/api";

type Entry = Assessment["assessments"][number];

function assessmentRoleLabel({ role, operation }: Pick<Entry, "role" | "operation">) {
  return role === "certificate_signature" ? "Issuer signature"
    : role === "certificate_subject_key" ? "Subject public key" : operation.replaceAll("_", " ");
}

export function assessmentTitle(entry: Pick<Entry, "role" | "algorithm" | "operation">) {
  const { role, algorithm } = entry;
  const label = assessmentRoleLabel(entry);
  return role === "source" ? `${algorithm} · ${label}` : `${label} · ${algorithm}`;
}

export function AssessmentLabel({ entry }: { entry: Pick<Entry, "role" | "algorithm" | "operation"> }) {
  const algorithm = <span className="mono">{entry.algorithm}</span>;
  const label = assessmentRoleLabel(entry);
  return entry.role === "source" ? <>{algorithm} · {label}</> : <>{label} · {algorithm}</>;
}

export function CertificateParameters({ role, configuration }: { role: Entry["role"]; configuration?: Entry["configuration"] | null }) {
  if (!configuration || role === "source") return null;
  const config = configuration;
  const rows = role === "certificate_signature" ? [
    ["Signature digest", config.signature_hash],
    ["Padding scheme", config.padding],
    ["MGF digest", config.signature_mgf_hash],
    ["Salt length", config.signature_salt_length == null ? null : `${config.signature_salt_length} bytes`],
  ] : [
    ["Subject key size", config.key_size_bits == null ? null : `${config.key_size_bits} bits`],
    ["Subject curve", config.named_curve],
    ["Basic Constraints CA", config.certificate_ca == null ? null : config.certificate_ca ? "Yes" : "No"],
    ["CA path length", config.certificate_path_length],
    ["Permitted key usage", config.certificate_key_usage?.map((flag) => flag.replaceAll("_", " ")).join(", ")],
  ];
  const available = rows.filter(([, value]) => value != null && value !== "");
  return available.length ? <dl className="term-list" aria-label="Certificate parameters">
    {available.map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="mono">{value}</dd></div>)}
  </dl> : null;
}
