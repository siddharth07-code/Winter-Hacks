"use client";

import dynamic from "next/dynamic";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { api, ApiError, errorMessage, type Assessment, type FindingGuidance, type Findings, type Graph } from "@/lib/api";
import type { ReportView } from "@/lib/views";
import { scanReportOptions } from "@/lib/jobs";
import { AssessmentLabel, assessmentTitle, CertificateParameters } from "./certificate-assessment";
import { FindingGuidanceDetails, GuidanceDialog } from "./standards-guidance";
import { Notice, StatLine, Tag } from "./ui";

const RiskChart = dynamic(() => import("./risk-chart").then((module) => module.RiskChart), { ssr: false });
const DependencyUniverse = dynamic(() => import("./observatory/dependency-universe").then((module) => module.DependencyUniverse), {
  ssr: false,
  loading: () => <p role="status" className="loading-state">Loading dependency explorer…</p>,
});
const PAGE_SIZE = 15;

function isTestSource(path: string) {
  const segments = path.toLowerCase().split("/");
  const filename = segments.pop() ?? "";
  return segments.some((segment) => /^(?:tests?|fixtures?|__tests__|__fixtures__|testdata|specs?)$/.test(segment)) ||
    /(?:^test_|_test\.[^.]+$|\.(?:spec|test)\.[^.]+$)/.test(filename);
}

function LoadingReport<T>({ query, children }: { query: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (query.isPending) return <p role="status" className="loading-state">Loading report…</p>;
  if (query.isError) {
    const expired = query.error instanceof ApiError && query.error.status === 404;
    const unavailable = query.error instanceof ApiError && query.error.status === 409;
    return <Notice title={expired ? "Scan unavailable" : unavailable ? "Report unavailable" : "Could not load report"}
      tone="error" action={!expired && <button className="button button-secondary" onClick={() => void query.refetch({ cancelRefetch: false })}>Retry report</button>}>
      {errorMessage(query.error)}
    </Notice>;
  }
  return children(query.data);
}

function Pagination({ count, page, setPage }: { count: number; page: number; setPage: (page: number) => void }) {
  if (count <= PAGE_SIZE) return null;
  const pages = Math.ceil(count / PAGE_SIZE);
  return (
    <nav className="pagination" aria-label="Report pages">
      <button type="button" className="icon-button" aria-label="Previous page" disabled={page === 0}
        onClick={() => setPage(page - 1)}><ChevronLeft size={18} aria-hidden="true" /></button>
      <span className="mono" aria-live="polite">{page + 1} / {pages}</span>
      <button type="button" className="icon-button" aria-label="Next page" disabled={page + 1 >= pages}
        onClick={() => setPage(page + 1)}><ChevronRight size={18} aria-hidden="true" /></button>
    </nav>
  );
}

function ReportDiagnostics({ errors }: { errors: string[] }) {
  if (!errors.length) return null;
  return <details className="report-errors"><summary>Input diagnostics ({errors.length})</summary>
    <ul>{errors.map((message, index) => <li key={index}>{message}</li>)}</ul>
  </details>;
}

const compactFindingsQuery = "(max-width: 760px)";
const compactFindings = () => window.matchMedia(compactFindingsQuery).matches;
function subscribeToFindingsLayout(notify: () => void) {
  const layout = window.matchMedia(compactFindingsQuery);
  layout.addEventListener("change", notify);
  return () => layout.removeEventListener("change", notify);
}

type FindingReportProps = { data: Findings } & (
  { id: string; sample?: never } |
  { id?: never; sample: { selectedId: string; guidance: FindingGuidance[] } }
);

export function FindingReport({ data, id, sample }: FindingReportProps) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(sample?.selectedId ?? null);
  const [dialogOpen, setDialogOpen] = useState(!!sample);
  const compact = useSyncExternalStore(subscribeToFindingsLayout, compactFindings, () => false);
  const dialog = useRef<HTMLDialogElement>(null);
  const selectedRow = useRef<HTMLButtonElement>(null);
  const detailsId = useId();
  const dialogTitleId = useId();
  useEffect(() => {
    const panel = dialog.current;
    if (!panel) return;
    if (compact && dialogOpen && !panel.open) panel.showModal();
    if (!compact && panel.open) panel.close();
  }, [compact, dialogOpen]);

  const needle = search.trim().toLowerCase();
  const filtered = data.findings.filter((item) =>
    [item.algorithm, item.file, item.operation, item.finding_id].some((value) => value.toLowerCase().includes(needle)));
  const visible = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const selected = visible.find((item) => item.finding_id === selectedId);
  const guidance = useQuery({
    ...scanReportOptions(id ?? "", "guidance", (scanId) => api.guidance(scanId, selected?.finding_id ?? ""), selected?.finding_id ?? ""),
    enabled: !sample && !!selected && (!compact || dialogOpen),
    staleTime: 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const bundledGuidance = sample?.guidance.find((item) => item.finding_id === selected?.finding_id);
  const details = selected && <FindingGuidanceDetails key={selected.finding_id} finding={selected}
    query={sample ? undefined : guidance} bundledGuidance={bundledGuidance} />;
  return (
    <section aria-label="Findings report">
      <StatLine values={[["Findings", data.summary.findings], ["Scanned files", data.summary.scanned_files], ["Skipped files", data.summary.skipped_files]]} />
      <ReportDiagnostics errors={data.errors} />
      {data.findings.length === 0 ? <Notice title="No cryptographic findings">The scanner found no supported operations in the files it analyzed.</Notice> : <>
        <div className="report-filter">
          <label htmlFor="finding-search">Filter findings</label>
          <input id="finding-search" className="input" type="search" value={search} placeholder="Algorithm, file, operation or ID"
            onChange={(event) => { setSearch(event.target.value); setPage(0); }} />
        </div>
        {visible.length === 0 ? <Notice title="No matching findings">Try a different algorithm, path, or operation.</Notice> :
          <div className="findings-split">
            <div>
              <ul className="findings-list" aria-label="Findings">
                {visible.map((item) => <li key={item.finding_id} data-finding-id={item.finding_id}>
                  <button type="button" className="findings-row"
                    ref={item.finding_id === selected?.finding_id ? selectedRow : undefined}
                    aria-current={item.finding_id === selected?.finding_id ? "true" : undefined}
                    aria-haspopup={compact ? "dialog" : undefined}
                    aria-controls={compact ? undefined : detailsId}
                    onClick={() => {
                      setSelectedId(item.finding_id);
                      if (compact) setDialogOpen(true);
                    }}>
                    <span className="findings-row-summary">
                      <span className="findings-row-identity">
                        <strong className="mono">{item.algorithm}</strong>{" "}
                        {item.metadata?.source_operation === "createHmac" ?
                          "keyed authentication" : item.operation.replaceAll("_", " ")}
                      </span>
                      <span className="findings-row-location">
                        <span className="mono">{item.file}:{item.line}:{item.column}</span>
                        {isTestSource(item.file) && <span className="finding-test-source">Test / fixture</span>}
                      </span>
                    </span>
                    <Tag label={item.risk} />
                  </button>
                </li>)}
              </ul>
              <Pagination count={filtered.length} page={page} setPage={setPage} />
            </div>
            {!compact && <aside className="findings-pane" id={detailsId} aria-label="Finding details" tabIndex={0}>
              {details || <p>Select a finding to view standards guidance.</p>}
            </aside>}
          </div>}
        <GuidanceDialog dialog={dialog} titleId={dialogTitleId} sample={!!sample} onClose={() => {
          setDialogOpen(false);
          selectedRow.current?.focus();
        }}>
          {compact && dialogOpen && details}
        </GuidanceDialog>
      </>}
    </section>
  );
}

function AssessmentReport({ data }: { data: Assessment }) {
  const [page, setPage] = useState(0);
  const levels = ["immediate", "high", "planned", "monitor"] as const;
  const counts = levels.map((level) => ({ label: level, count: data.assessments.filter((item) => item.priority.level === level).length }));
  const visible = data.assessments.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <section aria-label="Assessment report">
      <StatLine values={[["Assessments", data.summary.assessments], ["Human review", data.summary.human_review]]} />
      <ReportDiagnostics errors={data.scan_errors} />
      {visible.length === 0 ? <Notice title="No assessments">There are no cryptographic findings to assess in this scan.</Notice> : <>
        <section className="risk-chart" aria-labelledby="risk-heading">
          <h2 id="risk-heading">Migration urgency</h2>
          <dl className="risk-key">{counts.map(({ label, count }) => <div key={label}><dt><Tag label={label} /></dt><dd>{count}</dd></div>)}</dl>
          <div aria-hidden="true"><RiskChart counts={counts} /></div>
        </section>
        <ul className="detail-list">{visible.map((item) =>
          <li key={`${item.evidence.finding_id}/${item.role}`}>
            <details>
              <summary>
                <span className="detail-title"><strong><AssessmentLabel entry={item} /></strong>
                  <small className="mono">{item.evidence.file}:{item.evidence.line} · {item.evidence.finding_id}</small></span>
                <span className="detail-score"><Tag label={item.priority.level} /> <span className="mono">{item.priority.score}/100</span></span>
              </summary>
              <div className="detail-body">
                <CertificateParameters role={item.role} configuration={item.configuration} />
                <dl className="term-list">
                  <div><dt>Classical risk</dt><dd>{item.classical.algorithm.level} · {item.classical.algorithm.rationale}</dd></div>
                  <div><dt>Configuration risk</dt><dd>{item.classical.configuration.level} · {item.classical.configuration.rationale}</dd></div>
                  <div><dt>Quantum exposure</dt><dd>{item.quantum.exposure.replaceAll("_", " ")} · {item.quantum.rationale}</dd></div>
                  <div><dt>Confidence</dt><dd>{item.confidence.level}{item.confidence.human_review && " · Human review required"}</dd></div>
                </dl>
                {item.confidence.reasons.length > 0 && <ul className="diagnostics">{item.confidence.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
                {item.recommendations.map((recommendation, index) => (
                  <section className="recommendation" key={index}>
                    <h3>{recommendation.action}</h3><p>{recommendation.rationale}</p>
                    {recommendation.alternatives.length > 0 && <p>Alternatives · {recommendation.alternatives.join(", ")}</p>}
                    {recommendation.prerequisites.length > 0 && <ul className="diagnostics">{recommendation.prerequisites.map((step) => <li key={step}>{step}</li>)}</ul>}
                    <ul className="references">{recommendation.references.map((reference) => <li key={reference.identifier}>
                      {reference.url.startsWith("https://") ? <a href={reference.url} target="_blank" rel="noreferrer">{reference.identifier}</a> : reference.identifier}
                    </li>)}</ul>
                  </section>
                ))}
              </div>
            </details>
          </li>
        )}</ul>
        <Pagination count={data.assessments.length} page={page} setPage={setPage} />
      </>}
    </section>
  );
}

function DependencyReport({ data, assessment, hasFindings, id }: { data: Graph; assessment?: Assessment; hasFindings: boolean; id: string }) {
  const [page, setPage] = useState(0);
  const names = new Map(data.nodes.map((node) => [node.id, node.data.label]));
  const edges = data.edges.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <section aria-label="Dependency report">
      {data.nodes.length > 0 ? <DependencyUniverse graph={data} assessment={assessment} hasFindings={hasFindings} id={id} /> :
        <Notice title="No graph nodes">The analyzed archive did not produce a dependency graph.</Notice>}
      <StatLine values={[["Nodes", data.nodes.length], ["Relationships", data.edges.length], ["Cyclic components", data.strongly_connected_components.filter((item) => item.cyclic).length]]} />
      <ReportDiagnostics errors={data.errors} />
      {edges.length > 0 && <details className="atlas-source-table">
        <summary>All source relationships</summary>
        <div className="table-wrap" role="region" aria-label="Dependency relationships" tabIndex={0}>
          <table><thead><tr><th>From</th><th>To</th><th>Relationship</th><th>Evidence</th></tr></thead>
            <tbody>{edges.map((item) => <tr key={item.id}>
              <td className="path-cell">{names.get(item.source) ?? item.source}</td>
              <td className="path-cell">{names.get(item.target) ?? item.target}</td>
              <td>{item.type.replaceAll("_", " ")}<small><Tag label={item.data.resolution} /></small></td>
              <td className="mono path-cell">{item.data.evidence.path}:{item.data.evidence.line}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <Pagination count={data.edges.length} page={page} setPage={setPage} />
      </details>}
    </section>
  );
}

function StructuralOrder({ data }: { data: Graph }) {
  const [page, setPage] = useState(0);
  const ordered = data.migration_order;
  const names = new Map(data.nodes.map((node) => [node.id, node.data.label]));
  const position = new Map(ordered.map((step, index) => [step.component_id, index + 1]));
  const visible = ordered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <details>
      <summary>Complete structural ordering ({ordered.length} components)</summary>
      <p>Static dependency order for all analyzed source modules.</p>
      {visible.length ? <ol className="migration-list" start={page * PAGE_SIZE + 1}>
        {visible.map((step) => <li key={step.component_id}>
          <div className="migration-number mono" aria-hidden="true">{String(position.get(step.component_id)).padStart(2, "0")}</div>
          <div className="migration-body">
            <h2>{step.modules.map((module) => names.get(module) ?? module).join(", ")}</h2>
            {step.prerequisite_components.length > 0 && <p>After {step.prerequisite_components.map((id) => {
              const number = position.get(id);
              return number === undefined ? id : `component ${number}`;
            }).join(", ")}</p>}
            {step.review_reasons.length > 0 && <ul className="diagnostics">{step.review_reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          </div>
          <div className="migration-status">{step.priority_score != null && <span className="mono">{step.priority_score}/100</span>}
            {step.human_review && <Tag label="Review" />}</div>
        </li>)}
      </ol> : <p>No internal modules to order.</p>}
      <Pagination count={ordered.length} page={page} setPage={setPage} />
    </details>
  );
}

type Plan = NonNullable<Graph["migration_plan"]>;
type AssessmentEntry = Plan["candidates"][number];
type PlanComponent = Plan["components"][number];
type CertificateWorkItem = NonNullable<Plan["certificate_work_items"]>[number];

function MigrationAssessments({ items }: { items: AssessmentEntry[] }) {
  const [page, setPage] = useState(0);
  return <>
    <ul className="detail-list">{items.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((item) =>
      <li key={item.assessment_id}><details>
        <summary><span className="detail-title">
          <strong><AssessmentLabel entry={item} /></strong>
          <small className="mono">{item.evidence.path}:{item.evidence.line}:{item.evidence.column}</small>
        </span><Tag label={item.priority.level} /></summary>
        <div className="detail-body">
          <CertificateParameters role={item.role} configuration={item.configuration} />
          <p>Finding confidence · {item.confidence.level}{item.confidence.human_review && " · Finding review required"}</p>
          {item.confidence.reasons.length > 0 && <ul className="diagnostics">{item.confidence.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          {item.recommendations.map((recommendation, i) => <section className="recommendation" key={i}>
            <h3>{recommendation.action}</h3>
            <p>{recommendation.rationale}</p>
            {recommendation.alternatives.length > 0 && <p>Alternatives · {recommendation.alternatives.join(", ")}</p>}
            {recommendation.prerequisites.length > 0 && <ul className="diagnostics">{recommendation.prerequisites.map((value) => <li key={value}>{value}</li>)}</ul>}
            {recommendation.references.length > 0 && <p>References · {recommendation.references.map((ref) => ref.identifier).join(", ")}</p>}
          </section>)}
          <p className="mono">{item.evidence.finding_id} · {item.evidence.occurrence_ref}</p>
        </div>
      </details></li>)}
    </ul>
    <Pagination count={items.length} page={page} setPage={setPage} />
  </>;
}

function CertificateOccurrences({ entries }: { entries: AssessmentEntry[] }) {
  const [page, setPage] = useState(0);
  return <details>
    <summary>Occurrence evidence ({entries.length})</summary>
    <ul className="diagnostics">{entries.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((entry) =>
      <li key={entry.assessment_id}>
        <span className="mono">{entry.evidence.path}:{entry.evidence.line}:{entry.evidence.column}</span>
        <p className="mono">{entry.evidence.occurrence_ref}</p>
      </li>)}</ul>
    <Pagination count={entries.length} page={page} setPage={setPage} />
  </details>;
}

function CertificateWork({ items, entries, candidates, monitor }: {
  items: CertificateWorkItem[]; entries: Map<string, AssessmentEntry>;
  candidates: Map<string, AssessmentEntry>; monitor: Set<string>;
}) {
  const [page, setPage] = useState(0);
  return <section aria-label="Certificate work items">
    <h2>Certificate work items</h2>
    <p>Review key rotation and issuer reissuance separately. Chain trust and deployment compatibility are unverified.</p>
    <ul className="detail-list">{items.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((item) =>
      <li key={item.fingerprint_sha256}><details>
        <summary>Certificate <span className="mono" title={item.fingerprint_sha256}>{item.fingerprint_sha256.slice(0, 12)}</span></summary>
        <div className="detail-body">{item.actions.map((action) => {
          const occurrences = action.assessment_ids.flatMap((key) => entries.get(key) ?? []);
          const candidate = occurrences.find((entry) => candidates.has(entry.assessment_id));
          const monitored = occurrences.find((entry) => monitor.has(entry.assessment_id));
          const primary = candidate ?? monitored ?? occurrences[0];
          if (!primary) return null;
          return <section className="recommendation" aria-label={assessmentTitle(primary)} key={action.role}>
            {!candidate && <p>{monitored ? "Monitor" : "Insufficient evidence"}</p>}
            <MigrationAssessments items={[primary]} />
            <CertificateOccurrences entries={occurrences} />
          </section>;
        })}</div>
      </details></li>)}</ul>
    <Pagination count={items.length} page={page} setPage={setPage} />
  </section>;
}

function PlanContext({ component, label, edges, nodeName }: {
  component: PlanComponent; label: (id: string) => string;
  edges: Map<string, Graph["edges"][number]>; nodeName: (id: string) => string;
}) {
  const [page, setPage] = useState(0);
  const edgeIds = component.import_edges.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return <details>
    <summary>Structural context</summary>
    {component.prerequisite_components.length > 0 && <p>Direct prerequisites · {component.prerequisite_components.map(label).join(", ")}</p>}
    {component.consumer_components.length > 0 && <p>Direct consumers · {component.consumer_components.map(label).join(", ")}</p>}
    {component.structural_review_reasons.length > 0 && <ul className="diagnostics" aria-label="Structural review">
      {component.structural_review_reasons.map((reason) => <li key={reason}>{reason}</li>)}
    </ul>}
    {edgeIds.length > 0 && <ul className="diagnostics" aria-label="Import evidence">{edgeIds.map((id) => {
      const edge = edges.get(id);
      if (!edge) return null;
      const { evidence, resolution, confidence } = edge.data;
      return <li key={id}>
        {nodeName(edge.source)} → {nodeName(edge.target)} · {resolution} · {Math.round(confidence * 100)}% confidence
        <p className="mono">{evidence.path}:{evidence.line}:{evidence.column}</p>
        <p>{edge.data.rationale}</p>
      </li>;
    })}</ul>}
    <Pagination count={component.import_edges.length} page={page} setPage={setPage} />
  </details>;
}

function PlanComponents({ components, candidates, data }: {
  components: PlanComponent[]; candidates: Map<string, AssessmentEntry>; data: Graph;
}) {
  const [page, setPage] = useState(0);
  const nodes = new Map(data.nodes.map((node) => [node.id, node.data.label]));
  const edges = new Map(data.edges.map((edge) => [edge.id, edge]));
  const steps = new Map(data.migration_order.map((step) => [step.component_id, step]));
  const nodeName = (id: string) => nodes.get(id) ?? id;
  const label = (id: string) => steps.get(id)?.modules.map(nodeName).join(", ") ?? id;
  return <>
    <ol className="detail-list" start={page * PAGE_SIZE + 1}>
      {components.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((component) =>
        <li key={component.component_id}>
          <div className="migration-body">
            <h2>{label(component.component_id)}</h2>
            <MigrationAssessments items={component.assessment_ids.flatMap((key) => candidates.get(key) ?? [])} />
            <PlanContext component={component} label={label} edges={edges} nodeName={nodeName} />
          </div>
        </li>)}
    </ol>
    <Pagination count={components.length} page={page} setPage={setPage} />
  </>;
}

function MigrationReport({ data }: { data: Graph }) {
  const plan = data.migration_plan;
  const candidates = new Map(plan?.candidates.map((item) => [item.assessment_id, item]));
  const certificates = plan?.certificate_work_items ?? [];
  const certificateIds = new Set(certificates.flatMap((item) => item.actions.flatMap((action) => action.assessment_ids)));
  const allEntries = new Map(plan && [...plan.candidates, ...plan.monitor, ...plan.insufficient_evidence].map((item) =>
    [item.assessment_id, item] as const) || []);
  const actionable = plan?.components.filter((component) => component.assessment_ids.length > 0) ?? [];
  const related = plan?.components.filter((component) => component.assessment_ids.length === 0) ?? [];
  const unmapped = plan?.candidates.filter((item) => !item.source_modules.length && !certificateIds.has(item.assessment_id)) ?? [];
  const monitor = plan?.monitor.filter((item) => !certificateIds.has(item.assessment_id)) ?? [];
  const insufficient = plan?.insufficient_evidence.filter((item) => !certificateIds.has(item.assessment_id)) ?? [];
  return <section aria-label="Migration report">
    <ReportDiagnostics errors={data.errors} />
    {plan ? <>
      <StatLine values={[["Migration candidates", plan.candidate_work_item_count ?? plan.candidates.length],
        ["Monitor assessments", plan.monitor.length], ["Insufficient-evidence assessments", plan.insufficient_evidence.length]]} />
      <p>Ordering and consumers are based on static imports. Runtime impact is unknown.</p>
      {!plan.candidates.length && <Notice title="No migration candidates">There are no Planned, High, or Immediate assessments with sufficient evidence.</Notice>}
      {actionable.length > 0 && <section aria-label="Dependency-ordered migration candidates">
        <PlanComponents components={actionable} candidates={candidates} data={data} />
      </section>}
      {unmapped.length > 0 && <section aria-label="Migration candidates without source modules">
        <h2>Migration candidates without source modules</h2>
        <MigrationAssessments items={unmapped} />
      </section>}
      {certificates.length > 0 && <CertificateWork items={certificates} entries={allEntries} candidates={candidates}
        monitor={new Set(plan.monitor.map((item) => item.assessment_id))} />}
      {related.length > 0 && <details>
        <summary>Related structural components ({related.length})</summary>
        <PlanComponents components={related} candidates={candidates} data={data} />
      </details>}
      {monitor.length > 0 && <details><summary>Monitor ({monitor.length})</summary>
        <MigrationAssessments items={monitor} />
      </details>}
      {insufficient.length > 0 && <details><summary>Insufficient evidence ({insufficient.length})</summary>
        <MigrationAssessments items={insufficient} />
      </details>}
    </> : <Notice title="Migration plan unavailable">Run a new scan to generate the assessment-based plan.</Notice>}
    <StructuralOrder data={data} />
  </section>;
}

function FindingsView({ id }: { id: string }) {
  const query = useQuery(scanReportOptions(id, "findings", api.findings));
  return <LoadingReport query={query}>{(data) => <FindingReport data={data} id={id} />}</LoadingReport>;
}

function AssessmentView({ id }: { id: string }) {
  const query = useQuery(scanReportOptions(id, "assessment", api.assessment));
  return <LoadingReport query={query}>{(data) => <AssessmentReport data={data} />}</LoadingReport>;
}

function GraphView({ id, migration, artifacts }: { id: string; migration: boolean; artifacts: readonly string[] }) {
  const query = useQuery(scanReportOptions(id, "graph", api.graph));
  const assessment = useQuery({
    ...scanReportOptions(id, "assessment", api.assessment),
    enabled: !migration && artifacts.includes("assessment") &&
      !!query.data?.nodes.some((node) => node.type === "risk_assessment"),
  });
  return <LoadingReport query={query}>{(data) => migration ? <MigrationReport data={data} />
    : <DependencyReport data={data} assessment={assessment.data} hasFindings={artifacts.includes("findings")} id={id} />}</LoadingReport>;
}

export function Reports({ id, view, artifacts }: { id: string; view: ReportView; artifacts: readonly string[] }) {
  if (view === "findings") return <FindingsView id={id} />;
  if (view === "assessment") return <AssessmentView id={id} />;
  return <GraphView id={id} migration={view === "migration"} artifacts={artifacts} />;
}
