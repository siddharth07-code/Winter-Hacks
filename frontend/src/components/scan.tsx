"use client";

import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileArchive } from "lucide-react";
import { api, errorMessage, validScanId, type Job } from "@/lib/api";
import { authSessionVersion, authSubject } from "@/lib/auth-client";
import { inProgress, scanReportOptions, useJob } from "@/lib/jobs";
import { reportArtifacts, reportLabels, reportViews, type ReportView } from "@/lib/views";
import { useReportArrival } from "./observatory/intake-visual";
import { Reports } from "./reports";
import { NewScanLink, Notice, Tag } from "./ui";

const descriptions: Record<ReportView, string> = {
  findings: "Cryptographic observations and source locations.",
  assessment: "Classical risk, quantum exposure, and actions to review.",
  dependencies: "Static relationships between code, libraries, and cryptographic operations.",
  migration: "Dependency-aware migration order from the repository graph.",
};

function CbomDownload({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const download = useMutation({
    mutationFn: () => queryClient.fetchQuery(scanReportOptions(id, "cbom", api.cbom)),
    onSuccess: (cbom, { subject, version }: { subject: string | null; version: number }) => {
      if (!subject || subject !== authSubject() || version !== authSessionVersion()) return;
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
      <button className="button button-secondary" disabled={download.isPending}
        onClick={() => download.mutate({ subject: authSubject(), version: authSessionVersion() })}>
        <Download size={16} aria-hidden="true" /> {download.isPending ? "Downloading…" : "Download CBOM"}
      </button>
      {download.isError && <p role="alert" className="field-error">{errorMessage(download.error)}</p>}
    </div>
  );
}

function JobNotice({ job }: { job: Job }) {
  if (inProgress(job.state)) {
    const queued = job.state === "queued";
    return (
      <div className="notice scan-processing" role="status" data-scan-state={job.state}>
        <FileArchive key={job.state} className="repository-activity-icon" size={18} aria-hidden="true" />
        <div>
          <h2>{queued ? "Scan queued" : "Scan running"}</h2>
          <p className="notice-copy">{queued ? "Waiting for a scan worker." : "Analyzing the repository."}</p>
        </div>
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

function Overview({ job }: { job: Job }) {
  const artifacts = job.available_results ?? [];
  const available = !inProgress(job.state) && job.state !== "failed";
  const section = useReportArrival(available);
  if (!available) return null;
  return <section className="report-index" ref={section} aria-labelledby="report-index-heading">
    <div className="section-heading"><h2 id="report-index-heading">Report availability</h2></div>
    <ul>{reportViews.map((view) => <li key={view} className="report-index-row">
      <span><strong>{reportLabels[view]}</strong><small>{descriptions[view]}</small></span>
      <span className="mono">{artifacts.includes(reportArtifacts[view]) ? "Available" : "Unavailable"}</span>
    </li>)}</ul>
  </section>;
}

export function Scan({ id, view }: { id: string; view: ReportView | "overview" }) {
  const { query: job, expired: isExpired } = useJob(id);
  const valid = validScanId(id);
  const base = `/workspace/scans/${id}`;
  const title = view === "overview" ? "Scan overview" : reportLabels[view];
  const data = job.data;
  const artifacts = data?.available_results ?? [];

  return (
    <div className="shell work-page" data-report-view={view}>
      <header className="page-heading scan-heading">
        <div>
          <h1>{title}</h1>
          {valid && <p className="mono scan-id">{id}</p>}
          {view !== "overview" && <p>{descriptions[view]}</p>}
        </div>
        {data && !job.isError && !isExpired && <div className="scan-actions">
          <p role="status"><Tag label={data.state} /></p>
          {artifacts.includes("cbom") && <CbomDownload id={id} />}
        </div>}
      </header>
      {!valid ? <Notice title="Invalid scan ID" tone="error" action={<NewScanLink />}>Open a scan using the complete UUID.</Notice> :
        isExpired || job.isError ? (
          <Notice title={isExpired ? "Scan unavailable" : "Could not load scan"} tone="error"
            action={isExpired ? <NewScanLink /> : <button className="button button-secondary" onClick={() => void job.refetch({ cancelRefetch: false })}>Retry status</button>}>
            {isExpired ? "This scan is no longer available. Start a new scan to generate a fresh report." : errorMessage(job.error)}
          </Notice>
        ) : !data ? <p className="loading-state" role="status">Loading scan status…</p> : <>
          <nav className="report-nav" aria-label="Scan reports">
            <Link href={base} aria-current={view === "overview" ? "page" : undefined}>Overview</Link>
            {reportViews.map((report) => <Link key={report} href={`${base}/${report}`}
              aria-current={view === report ? "page" : undefined}>{reportLabels[report]}</Link>)}
          </nav>
          <JobNotice job={data} />
          {view === "overview" ? <Overview job={data} /> :
            !inProgress(data.state) && (artifacts.includes(reportArtifacts[view]) ?
              <Reports key={`${id}-${view}`} id={id} view={view} artifacts={artifacts} /> :
              data.state !== "failed" && <Notice title="Report unavailable">This scan did not generate the requested report. Check the scan diagnostics for details.</Notice>)}
        </>}
    </div>
  );
}
