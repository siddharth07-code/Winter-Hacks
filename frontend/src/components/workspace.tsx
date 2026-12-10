"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FileArchive, Upload } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { api, ApiError, errorMessage, validScanId } from "@/lib/api";
import { jobKey, rememberScan, useJob, useRecentScans } from "@/lib/jobs";
import { Notice, Tag } from "./ui";

function RecentScan({ id }: { id: string }) {
  const job = useJob(id);
  const state = job.isError
    ? (job.error instanceof ApiError && job.error.status === 404 ? "Expired" : "Unavailable")
    : (job.data?.state ?? "Checking");
  return (
    <li>
      <Link href={`/workspace/scans/${id}`} className="run-row">
        <span className="run-id mono">{id}</span><Tag label={state} /><ArrowRight size={16} aria-hidden="true" />
      </Link>
    </li>
  );
}

export function Workspace() {
  const recent = useRecentScans();
  const health = useQuery({ queryKey: ["health"], queryFn: ({ signal }) => api.health(signal) });
  const [id, setId] = useState("");
  const [invalid, setInvalid] = useState(false);
  const router = useRouter();

  function openScan(event: FormEvent) {
    event.preventDefault();
    const value = id.trim().toLowerCase();
    if (!validScanId(value)) {
      setInvalid(true);
      return;
    }
    rememberScan(value);
    router.push(`/workspace/scans/${value}`);
  }

  return (
    <div className="shell work-page">
      <header className="page-heading observatory-title">
        <div><h1>Dependency Explorer</h1><p>Repository scans and dependency investigations.</p></div>
        <p className="connection-label" role="status"><Tag label={health.isError ? "Offline" : health.isPending ? "Checking" : "Connected"} /></p>
      </header>
      <div className="workspace-grid observatory-ledger">
        <aside className="workspace-tools" aria-label="Scan history">
        <section>
          <div className="section-heading"><h2>Recent scans</h2><span>This session</span></div>
          {recent.length ? <ul className="run-list">{recent.map((item) => <RecentScan key={item} id={item} />)}</ul> :
            <p className="recent-empty">No scans in this session.</p>}
        </section>
          <details className="tool-section">
            <summary>Open a scan by ID</summary>
            <form onSubmit={openScan} noValidate>
              <label htmlFor="scan-id">Scan ID</label>
              <input id="scan-id" className="input mono" value={id} onChange={(event) => {
                setId(event.target.value); setInvalid(false);
              }} required aria-invalid={invalid} aria-describedby={invalid ? "scan-id-error" : undefined} />
              {invalid && <p className="field-error" id="scan-id-error" role="alert">Enter the complete scan UUID.</p>}
              <button className="button button-secondary" type="submit">Open scan <ArrowRight size={16} aria-hidden="true" /></button>
            </form>
          </details>
          {health.isError && <section className="tool-section api-status">
            <h2>API connection</h2>
            <p>{errorMessage(health.error)}</p><button className="button button-secondary" onClick={() => void health.refetch()}>Check again</button>
          </section>}
        </aside>
      </div>
    </div>
  );
}

function formatBytes(bytes: number): string {
  const format = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
  if (bytes >= 1024 * 1024) return `${format.format(bytes / (1024 * 1024))} MiB`;
  if (bytes >= 1024) return `${format.format(bytes / 1024)} KiB`;
  return `${format.format(bytes)} B`;
}

function RepositoryIntake() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [validation, setValidation] = useState("");
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const [progress, setProgress] = useState<number | null>(0);
  const activeUpload = useRef<AbortController | null>(null);
  useEffect(() => () => activeUpload.current?.abort(), []);
  const limits = useQuery({ queryKey: ["upload-limits"], queryFn: ({ signal }) => api.uploadLimits(signal) });
  const upload = useMutation({
    mutationFn: ({ file, signal }: { file: File; signal: AbortSignal }) => api.submit(file, setProgress, signal),
    onSuccess: (job) => {
      rememberScan(job.id);
      queryClient.setQueryData(jobKey(job.id), job);
      router.push(`/workspace/scans/${job.id}`);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 413) void limits.refetch();
    },
    onSettled: () => { activeUpload.current = null; },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (activeUpload.current || upload.isPending || upload.isSuccess) return;
    if (!file || !/\.zip$/i.test(file.name) || file.size === 0) {
      setValidation("Choose a non-empty ZIP archive.");
      return;
    }
    if (!limits.data) {
      if (limits.isPending) setValidation("Wait for the API to load its upload limits, then try again.");
      return;
    }
    if (file.size > limits.data.max_upload_bytes) {
      setValidation(`This ZIP exceeds the ${formatBytes(limits.data.max_upload_bytes)} upload limit. Remove generated files or split the repository.`);
      return;
    }
    setValidation("");
    setProgress(0);
    const controller = new AbortController();
    activeUpload.current = controller;
    upload.mutate({ file, signal: controller.signal });
  }

  function choose(archive: File | null) {
    setFile(archive);
    setValidation("");
    upload.reset();
  }

  function drag(event: DragEvent<HTMLLabelElement>) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    if (event.type === "dragenter") dragDepth.current++;
    if (event.type === "dragleave") dragDepth.current = Math.max(0, dragDepth.current - 1);
    setDragging(dragDepth.current > 0 && !upload.isPending && !upload.isSuccess);
  }

  return (
    <form className="upload-form observatory-intake" onSubmit={submit} noValidate>
      <label className="upload-picker" htmlFor="archive" data-dragging={dragging}
        onDragEnter={drag} onDragOver={drag} onDragLeave={drag} onDrop={(event) => {
          event.preventDefault();
          dragDepth.current = 0;
          setDragging(false);
          if (!upload.isPending && !upload.isSuccess) choose(event.dataTransfer.files[0] ?? null);
        }}>
        <span className="atlas-file-icon"><FileArchive size={20} strokeWidth={1.55} aria-hidden="true" /></span>
        <span className="atlas-file-choice">
          <span className="picker-label">Repository ZIP</span>
          <span className="intake-drop-hint">{dragging ? "Drop to select the archive" : "Drag an archive here or browse files"}</span>
        </span>
        <span className="picker-action">{file ? "Change file" : "Browse ZIP files"}</span>
        <input className="sr-only" type="file" id="archive" accept=".zip,application/zip" required
          disabled={upload.isPending || upload.isSuccess}
          aria-describedby={validation ? "archive-hint archive-error" : "archive-hint"} aria-invalid={Boolean(validation)}
          onChange={(event) => choose(event.target.files?.[0] ?? null)} />
      </label>
      <p id="archive-hint" className="upload-hint" role="status">
        {file && <><strong>{file.name}</strong> · {formatBytes(file.size)}<br /></>}
        {limits.data
          ? `Up to ${formatBytes(limits.data.max_upload_bytes)} per ZIP, ${formatBytes(limits.data.max_expanded_bytes)} expanded, ${limits.data.max_files.toLocaleString("en-US")} files, and ${formatBytes(limits.data.max_file_bytes)} per file.`
          : limits.isPending ? "Checking upload limits…" : "Upload limits unavailable."}
      </p>
      {validation && <p className="field-error" id="archive-error" role="alert">{validation}</p>}
      {limits.isError && !limits.data && <Notice title="Could not load upload limits" tone="error"
        action={<button type="button" className="button button-secondary" onClick={() => void limits.refetch()}>Retry connection</button>}>
        Check that the Qyphra API is running at the configured URL and allows this frontend origin.
      </Notice>}
      {upload.isError && <Notice title="Upload failed" tone="error">{errorMessage(upload.error)}</Notice>}
      {(upload.isPending || upload.isSuccess) && <div className="upload-progress">
        <progress aria-label="ZIP upload progress" max={100} value={progress ?? undefined} />
        <p role="status">{upload.isSuccess ? "ZIP accepted. Opening scan…" : progress === 100 ? "ZIP sent. Waiting for the API…" : "Sending ZIP…"}
          {progress !== null && progress < 100 && <span aria-hidden="true"> {progress}% sent</span>}
        </p>
      </div>}
      <div className="upload-footer">
        <button className="button button-primary" disabled={upload.isPending || upload.isSuccess || (limits.isError && !limits.data)}>
          <Upload size={17} aria-hidden="true" />{upload.isPending ? "Uploading…" : upload.isSuccess ? "Opening scan…" : "Upload and scan"}
        </button>
      </div>
    </form>
  );
}

export function NewScan() {
  return <div className="shell work-page">
    <header className="page-heading"><div><h1>New scan</h1><p>Upload a ZIP archive of your source repository.</p></div></header>
    <RepositoryIntake />
  </div>;
}
