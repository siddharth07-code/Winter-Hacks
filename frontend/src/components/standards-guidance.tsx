"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode, RefObject } from "react";
import { X } from "lucide-react";
import { ApiError, errorMessage, type FindingGuidance, type Findings } from "@/lib/api";
import { Notice } from "./ui";

function Citation({ item }: { item: FindingGuidance["evidence"][number] }) {
  const location = item.page_start === null ? item.section_id && `§${item.section_id}` : `p. ${item.page_start}`;
  const label = [item.revision, location].filter(Boolean).join(" ");
  return (
    <li className="guidance-citation">
      {item.supports.map(({ statement }) => <p key={statement}>{statement}</p>)}
      {item.status === "superseded" && <p>Superseded{item.superseded_by && ` by ${item.superseded_by}`}</p>}
      <details>
        <summary>{label} · View excerpt</summary>
        <blockquote>{item.excerpt}</blockquote>
        <details>
          <summary>Citation details</summary>
          {item.citation_url.startsWith("https://") ?
            <a href={item.citation_url} target="_blank" rel="noreferrer">{item.publication}</a> : <p>{item.publication}</p>}
          <dl>
            <div><dt>Revision</dt><dd>{item.revision}</dd></div>
            <div><dt>Source SHA-256</dt><dd className="mono">{item.sha256}</dd></div>
          </dl>
        </details>
      </details>
    </li>
  );
}

const reasonLabels: Record<string, string> = {
  obsolete_tls_setting: "Obsolete TLS setting",
  rsa_size_unknown: "RSA size is unknown",
};

function GuidanceContent({ data }: { data: FindingGuidance }) {
  const observation = data.observation;
  const reason = reasonLabels[data.reason] ?? data.reason.replaceAll("_", " ");
  return (
    <div className="guidance-content" aria-label="Guidance result" role="region">
      <div>
        <p className="guidance-status">{data.status === "recommendation" ? "Recommendation" : "Manual review"}</p>
        <h3>{data.action}</h3>
        <p className="guidance-reason">{reason}</p>
      </div>
      <div className="guidance-context">
        <p><strong>Source</strong> <span className="mono">{data.file}:{data.line}</span></p>
        {observation.configured_version && <p>
          <strong>Configured protocol</strong> {observation.configured_version} · {observation.setting_kind}
        </p>}
        {observation.algorithm === "TLS" && <p><strong>Negotiated protocol</strong> <span>Unknown</span></p>}
        {observation.algorithm === "RSA" && <p><strong>RSA modulus length</strong> <span>
          {observation.key_size_bits == null ? "Unknown" : `${observation.key_size_bits} bits`}
        </span></p>}
        {data.unknowns.length > 0 && <div>
          <h4>What remains unknown</h4>
          <ul className="diagnostics">{data.unknowns.map((item) => <li key={item}>{item}</li>)}</ul>
        </div>}
      </div>
      {data.evidence.length ?
        <ul className="guidance-citations">{data.evidence.map((item) => <Citation key={item.id} item={item} />)}</ul> :
        <p className="guidance-reason">{data.evidence_reason ?? "No qualifying standards evidence."}</p>}
      {data.conflicting_evidence.length > 0 && <details>
        <summary>Conflicting evidence</summary>
        <ul className="guidance-citations">{data.conflicting_evidence.map((item) => <Citation key={item.id} item={item} />)}</ul>
      </details>}
    </div>
  );
}

export function FindingGuidanceDetails({ finding, query, bundledGuidance }: {
  finding: Findings["findings"][number];
  query?: UseQueryResult<FindingGuidance>;
  bundledGuidance?: FindingGuidance;
}) {
  const unavailable = query?.error instanceof ApiError && query.error.status === 503;
  const guidance = bundledGuidance ?? query?.data;
  return (
    <>
      {query?.isFetching ? <p className="loading-state" role="status">Loading guidance…</p> :
        query?.isError ? <Notice title={unavailable ? "Standards corpus unavailable" : "Could not load guidance"} tone="error"
          action={<button className="button button-secondary" onClick={() => void query.refetch()}>Retry guidance</button>}>
          {errorMessage(query.error)}
        </Notice> : guidance && <GuidanceContent data={guidance} />}
      <details className="finding-evidence guidance-source">
        <summary>Source evidence</summary>
        <dl className="guidance-context">
          <div><dt>Location</dt><dd className="mono">{finding.file}:{finding.line}:{finding.column}</dd></div>
          <div><dt>Finding ID</dt><dd className="mono">{finding.finding_id}</dd></div>
          <div><dt>Library</dt><dd>{finding.library}</dd></div>
        </dl>
        {finding.evidence && <pre>{finding.evidence}</pre>}
      </details>
    </>
  );
}

export function GuidanceDialog({ dialog, titleId, onClose, children, sample }: {
  dialog: RefObject<HTMLDialogElement | null>;
  titleId: string;
  onClose: () => void;
  children: ReactNode;
  sample?: boolean;
}) {
  return (
    <dialog ref={dialog} className="guidance-dialog" aria-labelledby={titleId} onClose={onClose}>
      <header className="guidance-header">
        <h2 id={titleId}>{sample ? "Read-only sample audit" : "Standards guidance"}</h2>
        <button type="button" className="icon-button" aria-label="Close guidance" onClick={() => dialog.current?.close()}>
          <X size={17} aria-hidden="true" />
        </button>
      </header>
      {children}
    </dialog>
  );
}
