"use client";

import dynamic from "next/dynamic";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { api, ApiError, errorMessage, type Assessment, type Findings, type Graph } from "@/lib/api";
import type { ReportView } from "@/lib/views";
import { Notice, StatLine, Tag } from "./ui";

const RiskChart = dynamic(() => import("./risk-chart").then((module) => module.RiskChart), { ssr: false });
const DependencyUniverse = dynamic(() => import("./observatory/dependency-universe").then((module) => module.DependencyUniverse), {
  ssr: false,
  loading: () => <p role="status" className="loading-state">Loading dependency explorer…</p>,
});
const PAGE_SIZE = 15;

function LoadingReport<T>({ query, children }: { query: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (query.isPending) return <p role="status" className="loading-state">Loading report…</p>;
  if (query.isError) {
    const expired = query.error instanceof ApiError && query.error.status === 404;
    const unavailable = query.error instanceof ApiError && query.error.status === 409;
    return <Notice title={expired ? "Scan expired" : unavailable ? "Report unavailable" : "Could not load report"}
      tone="error" action={!expired && <button className="button button-secondary" onClick={() => void query.refetch()}>Retry report</button>}>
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

function FindingReport({ data }: { data: Findings }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const needle = search.trim().toLowerCase();
  const filtered = data.findings.filter((item) =>
    [item.algorithm, item.file, item.operation, item.finding_id].some((value) => value.toLowerCase().includes(needle)));
  const visible = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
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
          <div className="table-wrap" role="region" aria-label="Findings table" tabIndex={0}>
            <table><thead><tr><th>Algorithm</th><th>Operation</th><th>Source</th><th>Risk</th></tr></thead>
              <tbody>{visible.map((item) => <tr key={item.finding_id}>
                <td><strong>{item.algorithm}</strong><small className="mono">{item.finding_id}</small></td>
                <td>{item.operation.replaceAll("_", " ")}<small>{item.library}</small></td>
                <td className="path-cell"><span className="mono">{item.file}:{item.line}:{item.column}</span>
                  {item.evidence && <details className="finding-evidence"><summary>Source evidence</summary><pre>{item.evidence}</pre></details>}
                </td>
                <td><Tag label={item.risk} /></td>
              </tr>)}</tbody>
            </table>
          </div>}
        <Pagination count={filtered.length} page={page} setPage={setPage} />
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
                <span className="detail-title"><strong>{item.algorithm} · {item.operation.replaceAll("_", " ")}</strong>
                  <small className="mono">{item.evidence.file}:{item.evidence.line} · {item.evidence.finding_id}</small></span>
                <span className="detail-score"><Tag label={item.priority.level} /> <span className="mono">{item.priority.score}/100</span></span>
              </summary>
              <div className="detail-body">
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

function DependencyReport({ data, assessment, findings, id }: { data: Graph; assessment?: Assessment; findings?: Findings; id: string }) {
  const [page, setPage] = useState(0);
  const names = new Map(data.nodes.map((node) => [node.id, node.data.label]));
  const edges = data.edges.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <section aria-label="Dependency report">
      {data.nodes.length > 0 ? <DependencyUniverse graph={data} assessment={assessment} findings={findings} id={id} /> :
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

function MigrationReport({ data }: { data: Graph }) {
  const [page, setPage] = useState(0);
  const ordered = data.migration_order;
  const names = new Map(data.nodes.map((node) => [node.id, node.data.label]));
  const position = new Map(ordered.map((step, index) => [step.component_id, index + 1]));
  const visible = ordered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <section aria-label="Migration report">
      <StatLine values={[["Migration steps", ordered.length], ["Human review", ordered.filter((step) => step.human_review).length]]} />
      <ReportDiagnostics errors={data.errors} />
      {visible.length ? <ol className="migration-list" start={page * PAGE_SIZE + 1}>
        {visible.map((step) => <li key={step.component_id}>
          <div className="migration-number mono" aria-hidden="true">{String(position.get(step.component_id)).padStart(2, "0")}</div>
          <div className="migration-body">
            <h2>{step.modules.map((module) => names.get(module) ?? module).join(", ")}</h2>
            {step.prerequisite_components.length > 0 && <p>After {step.prerequisite_components.map((id) => {
              const number = position.get(id);
              return number === undefined ? id : `step ${number}`;
            }).join(", ")}</p>}
            {step.review_reasons.length > 0 && <ul className="diagnostics">{step.review_reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          </div>
          <div className="migration-status">{step.priority_score != null && <span className="mono">{step.priority_score}/100</span>}
            {step.human_review && <Tag label="Review" />}</div>
        </li>)}
      </ol> : <Notice title="No migration steps">The graph did not identify any internal modules to order.</Notice>}
      <Pagination count={ordered.length} page={page} setPage={setPage} />
    </section>
  );
}

function FindingsView({ id }: { id: string }) {
  const query = useQuery({ queryKey: ["report", id, "findings"], queryFn: ({ signal }) => api.findings(id, signal) });
  return <LoadingReport query={query}>{(data) => <FindingReport data={data} />}</LoadingReport>;
}

function AssessmentView({ id }: { id: string }) {
  const query = useQuery({ queryKey: ["report", id, "assessment"], queryFn: ({ signal }) => api.assessment(id, signal) });
  return <LoadingReport query={query}>{(data) => <AssessmentReport data={data} />}</LoadingReport>;
}

function GraphView({ id, migration, artifacts }: { id: string; migration: boolean; artifacts: readonly string[] }) {
  const query = useQuery({ queryKey: ["report", id, "graph"], queryFn: ({ signal }) => api.graph(id, signal) });
  const assessment = useQuery({
    queryKey: ["report", id, "assessment"], queryFn: ({ signal }) => api.assessment(id, signal),
    enabled: !migration && artifacts.includes("assessment"),
  });
  const findings = useQuery({
    queryKey: ["report", id, "findings"], queryFn: ({ signal }) => api.findings(id, signal),
    enabled: !migration && artifacts.includes("findings"),
  });
  return <LoadingReport query={query}>{(data) => migration ? <MigrationReport data={data} />
    : <DependencyReport data={data} assessment={assessment.data} findings={findings.data} id={id} />}</LoadingReport>;
}

export function Reports({ id, view, artifacts }: { id: string; view: ReportView; artifacts: readonly string[] }) {
  if (view === "findings") return <FindingsView id={id} />;
  if (view === "assessment") return <AssessmentView id={id} />;
  return <GraphView id={id} migration={view === "migration"} artifacts={artifacts} />;
}
