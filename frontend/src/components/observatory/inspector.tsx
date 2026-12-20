import Link from "next/link";
import { useState } from "react";
import type { Findings, Graph } from "@/lib/api";
import { AssessmentLabel, CertificateParameters } from "../certificate-assessment";
import { Tag } from "../ui";
import { kindLabels, type AssessmentContext, type GraphEdge, type GraphNode } from "./graph-data";

type Props = {
  node: GraphNode;
  edges: GraphEdge[];
  impact?: Pick<Graph["impacts"][number], "evidence_files" | "seed_modules" | "structural_blast_radius" | "confirmed_structural_dependents" | "runtime_impact">;
  migration?: Graph["migration_order"][number];
  findings: Map<string, Findings["findings"][number]>;
  assessments: AssessmentContext[];
  nodes: Map<string, GraphNode>;
  base: string;
  open: boolean;
  page: number;
  onPage: (page: number) => void;
  toggle: () => void;
  onSelect: (id: string) => void;
  reveal: () => void;
};

export function RelationshipProvenance({ edge }: { edge: GraphEdge }) {
  const { evidence, confidence, rationale, resolution } = edge.data;
  return <>
    <p>{edge.type.replaceAll("_", " ")} · {resolution} · {Math.round(confidence * 100)}% confidence</p>
    <p className="mono">{evidence.path}:{evidence.line}:{evidence.column}</p>
    <p>Source construct · {evidence.construct}</p>
    {evidence.specifier && <p className="mono">{evidence.specifier}</p>}
    {evidence.imported_member && <p>Imported member · {evidence.imported_member}</p>}
    {evidence.relative_level > 0 && <p>Relative import level · {evidence.relative_level}</p>}
    {evidence.aliases.length > 0 && <p>Aliases · {evidence.aliases.join(", ")}</p>}
    <p>{rationale}</p>
    {evidence.finding_id && <p className="mono">{evidence.finding_id}</p>}
    {evidence.occurrence_ref && <p className="mono">{evidence.occurrence_ref}</p>}
    {evidence.assessment_id && <p className="mono">{evidence.assessment_id}</p>}
    <p className="mono">{edge.id}</p>
  </>;
}

function EdgeEvidence({ edge, other, incoming, onSelect }: {
  edge: GraphEdge; other: string; incoming: boolean; onSelect: () => void;
}) {
  return <li>
    <button type="button" className="instrument-link" onClick={onSelect}>
      <span aria-hidden="true">{incoming ? "←" : "→"}</span> {other}
    </button>
    <details><summary>Source evidence</summary>
      <RelationshipProvenance edge={edge} />
    </details>
  </li>;
}

function ComponentLinks({ label, ids, nodes, onSelect }: Pick<Props, "nodes" | "onSelect"> & { label: string; ids: string[] }) {
  const [limit, setLimit] = useState(8);
  if (!ids.length) return null;
  return <details><summary>{label} ({ids.length})</summary>
    <ul>{ids.slice(0, limit).map((id) => <li key={id}>
      <button type="button" className="instrument-link" onClick={() => onSelect(id)}>{nodes.get(id)?.data.label ?? id}</button>
    </li>)}</ul>
    {limit < ids.length && <button type="button" className="instrument-link" onClick={() => setLimit(limit + 8)}>Show more {label.toLowerCase()}</button>}
  </details>;
}

export function Inspector({ node, edges, impact, migration, findings, assessments, nodes, base,
  open, toggle, page, onPage, onSelect, reveal }: Props) {
  const finding = findings.get(node.data.finding_id ?? "");
  const evidencePages = Math.ceil(edges.length / 8);
  const links = edges.slice(page * 8, (page + 1) * 8);
  const [assessmentLimit, setAssessmentLimit] = useState(6);
  return <aside className="universe-inspector" aria-label="Evidence inspector">
    <button type="button" className="inspector-toggle" onClick={toggle} aria-expanded={open} aria-controls="node-evidence">
      Evidence inspector <span aria-hidden="true">{open ? "−" : "+"}</span>
    </button>
    {open && <div id="node-evidence" className="inspector-body">
      <p className="instrument-caption">{kindLabels[node.type]}</p>
      <h3>{node.data.path || node.data.algorithm ? <span className="mono">{node.data.label}</span> : node.data.label}</h3>
      {(node.data.path || finding) && <p className="mono">{finding
        ? `${finding.file}:${finding.line}:${finding.column}` : node.data.path}</p>}
      {finding?.evidence && <pre>{finding.evidence}</pre>}
      {node.data.occurrence_ref && <details><summary>Finding references</summary>
        <p className="mono">{node.data.finding_id}</p><p className="mono">{node.data.occurrence_ref}</p>
        {node.data.assessment_id && <p className="mono">{node.data.assessment_id}</p>}
      </details>}
      {assessments.length > 0 && <section className="inspector-section">
        <h4>Risk and migration ({assessments.length})</h4>
        {assessments.slice(0, assessmentLimit).map(({ assessment: item, node: record, edge }) =>
          <details key={edge.id}>
            <summary>{item ? <AssessmentLabel entry={item} /> : record.data.label} · <span className="mono">{edge.data.evidence.path}:{edge.data.evidence.line}</span></summary>
            {item ? <>
              <Tag label={item.priority.level} />
              <CertificateParameters role={item.role} configuration={item.configuration} />
              <p>Assessment confidence · {item.confidence.level}{item.confidence.human_review && " · Human review required"}</p>
              <p>Quantum exposure · {item.quantum.exposure.replaceAll("_", " ")}</p>
              {item.recommendations.map((recommendation, i) => <div key={i}>
                <p><strong>{recommendation.action}</strong></p>
                {recommendation.alternatives.length > 0 && <p>Alternatives · {recommendation.alternatives.join(", ")}</p>}
                <p>{recommendation.rationale}</p>
                {recommendation.prerequisites.length > 0 && <ul>{recommendation.prerequisites.map((step) => <li key={step}>{step}</li>)}</ul>}
                {recommendation.references.length > 0 && <p>Standards · {recommendation.references.map((ref) => ref.identifier).join(", ")}</p>}
              </div>)}
            </> : <p>Assessment details are unavailable{record.data.priority_score != null && ` · Priority ${record.data.priority_score}/100`}</p>}
            <RelationshipProvenance edge={edge} />
          </details>)}
        {assessmentLimit < assessments.length && <button type="button" className="instrument-link" onClick={() => setAssessmentLimit(assessmentLimit + 6)}>Show more assessments</button>}
        <Link className="inline-link" href={`${base}/assessment`}>View assessment report</Link>
      </section>}
      {impact && <section className="inspector-section">
        <h4>Structural blast radius</h4>
        <p>{impact.structural_blast_radius.length} modules · {impact.confirmed_structural_dependents.length} confirmed structural dependents</p>
        <p>Runtime impact · {impact.runtime_impact}</p>
        <ComponentLinks label="Source modules" ids={impact.seed_modules} nodes={nodes} onSelect={onSelect} />
        <ComponentLinks label="Evidence files" ids={impact.evidence_files} nodes={nodes} onSelect={onSelect} />
        <ComponentLinks label="Confirmed structural dependents" ids={impact.confirmed_structural_dependents} nodes={nodes} onSelect={onSelect} />
        <ComponentLinks label="See affected modules" ids={impact.structural_blast_radius} nodes={nodes} onSelect={onSelect} />
      </section>}
      {migration && <section className="inspector-section">
        <h4>Migration preview</h4>
        <p>{migration.prerequisite_components.length} prerequisite components{migration.human_review ? " · Human review" : ""}</p>
        <Link className="inline-link" href={`${base}/migration`}>View migration order</Link>
      </section>}
      <section className="inspector-section">
        <div className="inspector-heading"><h4>Relationships <span className="mono">{edges.length}</span></h4>
          <button type="button" className="instrument-link" onClick={reveal} disabled={!edges.length}>Show on map</button></div>
        {!edges.length && <p>No relationships for this node.</p>}
        <ul className="inspector-relationships">{links.map((edge) => {
          const incoming = edge.target === node.id && edge.source !== node.id;
          const other = incoming ? edge.source : edge.target;
          return <EdgeEvidence key={edge.id} edge={edge} other={nodes.get(other)?.data.label ?? other}
            incoming={incoming} onSelect={() => onSelect(other)} />;
        })}</ul>
        {evidencePages > 1 && <div className="universe-pager">
          <button type="button" className="instrument-link" disabled={!page} onClick={() => onPage(page - 1)} aria-label="Previous evidence page">←</button>
          <span className="mono">{page + 1} / {evidencePages}</span>
          <button type="button" className="instrument-link" disabled={page + 1 >= evidencePages} onClick={() => onPage(page + 1)} aria-label="Next evidence page">→</button>
        </div>}
      </section>
    </div>}
  </aside>;
}
