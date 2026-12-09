"use client";

import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Download } from "lucide-react";
import { api, ApiError, errorMessage, validScanId, type Job } from "@/lib/api";
import { inProgress, useJob } from "@/lib/jobs";
import { reportArtifacts, reportLabels, reportViews, type ReportView } from "@/lib/views";
import { Reports } from "./reports";
import { NewScanLink, Notice, Tag } from "./ui";

const descriptions: Record<ReportView, string> = {
  findings: "Cryptographic observations and source locations.",
  assessment: "Classical risk, quantum exposure, and actions to review.",
  dependencies: "Static relationships between code, libraries, and cryptographic operations.",
  migration: "Dependency-aware migration order from the repository graph.",
};

function CbomDownload({ id }: { id: string }) {
  const download = useMutation({
    mutationFn: () => api.cbom(id),
    onSuccess: (cbom) => {
      const url = URL.createObjectURL(new Blob([JSON.stringify(cbom, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `qyphra-${id}.cbom.json`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  return (
    <div>
      <button className="button button-secondary" disabled={download.isPending} onClick={() => download.mutate()}>
        <Download size={16} aria-hidden="true" /> {download.isPending ? "Downloading…" : "Download CBOM"}
      </button>
      {download.isError && <p role="alert" className="field-error">{errorMessage(download.error)}</p>}
    </div>
  );
}

function JobNotice({ job }: { job: Job }) {
  if (inProgress(job.state)) {
    return (
      <div role="status">
        <Notice title={job.state === "queued" ? "Scan queued" : "Scan running"}>
          {job.state === "queued" ? "Your archive is waiting for a local worker." : "Qyphra is analyzing the archive."} This page refreshes automatically.
        </Notice>
      </div>
    );
  }
  if (job.state !== "partial" && job.state !== "failed") return null;
  return (
    <Notice title={job.state === "partial" ? "Partial results" : "Scan failed"}
      tone={job.state === "partial" ? "warning" : "error"}
      action={job.state === "failed" ? <NewScanLink /> : undefined}>
      {job.diagnostics?.length ? (
        <ul className="diagnostics">
          {job.diagnostics.map((item, index) => (
            <li key={`${item.code}-${index}`}>{item.artifact && <strong>{item.artifact} · </strong>}{item.message}</li>
          ))}
        </ul>
      ) : <p>{job.state === "partial" ? "Available reports are listed below." : "Review your ZIP archive and submit a new scan."}</p>}
    </Notice>
  );
}

function Overview({ job, base }: { job: Job; base: string }) {
  const artifacts = job.available_results ?? [];
  if (inProgress(job.state) || job.state === "failed") return null;
  return (
    <section className="report-index" aria-labelledby="report-index-heading">
      <div className="section-heading"><h2 id="report-index-heading">Reports</h2></div>
      <ul>
        {reportViews.map((view) => {
          const available = artifacts.includes(reportArtifacts[view]);
          return (
            <li key={view}>
              {available ? <Link href={`${base}/${view}`} className="report-index-row">
                <span><strong>{reportLabels[view]}</strong><small>{descriptions[view]}</small></span>
                <ArrowRight size={18} aria-hidden="true" />
              </Link> : <div className="report-index-row">
                <span><strong>{reportLabels[view]}</strong><small>Unavailable for this scan.</small></span>
              </div>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function Scan({ id, view }: { id: string; view: ReportView | "overview" }) {
  const job = useJob(id);
  const valid = validScanId(id);
  const base = `/workspace/scans/${id}`;
  const title = view === "overview" ? "Scan overview" : reportLabels[view];
  const isExpired = job.error instanceof ApiError && job.error.status === 404;
  const data = job.data;
  const artifacts = data?.available_results ?? [];

  return (
    <div className="shell work-page">
      <Link href="/workspace" className="back-link"><ArrowLeft size={16} aria-hidden="true" /> Workspace</Link>
      <header className="page-heading scan-heading">
        <div>
          <h1>{title}</h1>
          {valid && <p className="mono scan-id">{id}</p>}
          {view !== "overview" && <p>{descriptions[view]}</p>}
        </div>
        {data && !job.isError && <div className="scan-actions">
          <p role="status"><Tag label={data.state} /></p>
          {artifacts.includes("cbom") && <CbomDownload id={id} />}
        </div>}
      </header>
      {!valid ? <Notice title="Invalid scan ID" tone="error" action={<NewScanLink />}>Open a scan using the complete UUID.</Notice> :
        job.isError ? (
          <Notice title={isExpired ? "Scan expired or unavailable" : "Could not load scan"} tone="error"
            action={isExpired ? <NewScanLink /> : <button className="button button-secondary" onClick={() => void job.refetch()}>Retry status</button>}>
            {isExpired ? "The local API may have restarted or evicted this scan. Submit the archive again to regenerate its reports." : errorMessage(job.error)}
          </Notice>
        ) : !data ? <p className="loading-state" role="status">Loading scan status…</p> : <>
          <nav className="report-nav" aria-label="Scan reports">
            <Link href={base} aria-current={view === "overview" ? "page" : undefined}>Overview</Link>
            {reportViews.map((report) => <Link key={report} href={`${base}/${report}`}
              aria-current={view === report ? "page" : undefined}>{reportLabels[report]}</Link>)}
          </nav>
          <JobNotice job={data} />
          {view === "overview" ? <Overview job={data} base={base} /> :
            !inProgress(data.state) && (artifacts.includes(reportArtifacts[view]) ?
              <Reports key={`${id}-${view}`} id={id} view={view} /> :
              data.state !== "failed" && <Notice title="Report unavailable">This scan did not generate the requested report. Check the scan diagnostics for details.</Notice>)}
        </>}
    </div>
  );
}
