"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FileArchive, Trash2, Upload } from "lucide-react";
import { useEffect, useId, useRef, useState, type DragEvent, type FormEvent } from "react";
import { api, ApiError, errorMessage, validScanId, type Job } from "@/lib/api";
import { authSessionVersion, authSubject, useAuth } from "@/lib/auth-client";
import { forgetScan, jobKey, rememberScan, useJob, useRecentScans } from "@/lib/jobs";
import { Notice, Tag } from "./ui";

const historyKey = (subject: string | null) => ["scan-history", subject];
const isActiveState = (state: string) =>
  state === "queued" || state === "running" || state === "Checking";

function RecentScan({
  id,
  deletingId,
  onRequestDelete,
}: {
  id: string;
  deletingId: string | null;
  onRequestDelete: (id: string, state: string) => void;
}) {
  const { query: job } = useJob(id);
  const state = job.isError ? "Unavailable" : (job.data?.state ?? "Checking");
  return (
    <ScanHistoryRow
      id={id}
      state={state}
      deleting={deletingId === id}
      onRequestDelete={onRequestDelete}
    />
  );
}

function ScanHistoryRow({
  id,
  state,
  deleting,
  onRequestDelete,
}: {
  id: string;
  state: string;
  deleting: boolean;
  onRequestDelete: (id: string, state: string) => void;
}) {
  const active = isActiveState(state);
  const label = active
    ? `Cannot delete active scan ${id}`
    : `Delete scan ${id}`;
  return (
    <li className="run-item">
      <Link href={`/workspace/scans/${id}`} className="run-row">
        <span className="run-id mono">{id}</span>
        <Tag label={state} />
        <ArrowRight size={16} aria-hidden="true" />
      </Link>
      <button
        type="button"
        className="icon-button run-delete"
        aria-label={label}
        title={active ? "Wait for the scan to finish before deleting it" : "Delete scan"}
        disabled={active || deleting}
        onClick={() => onRequestDelete(id, state)}
      >
        <Trash2 size={15} strokeWidth={1.7} aria-hidden="true" />
      </button>
    </li>
  );
}

function DeleteScanDialog({
  scanId,
  pending,
  error,
  onCancel,
  onConfirm,
}: {
  scanId: string | null;
  pending: boolean;
  error: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const descId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (scanId && !dialog.open) {
      dialog.showModal();
      cancelRef.current?.focus();
    } else if (!scanId && dialog.open) {
      dialog.close();
    }
  }, [scanId]);

  return (
    <dialog
      ref={dialogRef}
      className="guidance-dialog delete-dialog"
      aria-labelledby={titleId}
      aria-describedby={descId}
      onCancel={(event) => {
        if (pending) {
          event.preventDefault();
          return;
        }
        onCancel();
      }}
      onClose={() => {
        if (!pending && scanId) onCancel();
      }}
    >
      <div className="guidance-header">
        <h2 id={titleId}>Delete scan</h2>
      </div>
      <div className="delete-dialog-body">
        <p id={descId}>
          This permanently removes the stored scan record and its generated reports
          (findings, assessment, dependency graph, and CBOM). This action cannot be undone.
        </p>
        {scanId && <p className="delete-dialog-id mono">{scanId}</p>}
        {error && <p className="field-error" role="alert">{error}</p>}
      </div>
      <div className="delete-dialog-actions">
        <button
          ref={cancelRef}
          type="button"
          className="button button-secondary"
          disabled={pending}
          onClick={onCancel}
        >
          Cancel
        </button>
        <button
          type="button"
          className="button button-danger"
          disabled={pending}
          onClick={onConfirm}
        >
          {pending ? "Deleting…" : "Delete scan"}
        </button>
      </div>
    </dialog>
  );
}

export function Workspace() {
  const queryClient = useQueryClient();
  const recent = useRecentScans();
  const subject = useAuth().session?.subject ?? null;
  const history = useInfiniteQuery({
    queryKey: historyKey(subject),
    queryFn: ({ pageParam, signal }) => api.scanHistory(pageParam, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    enabled: Boolean(subject),
    staleTime: 30_000,
  });
  const persistent = history.data?.pages[0]?.persistent;
  const scans = Array.from(
    new Map<string, Job>(history.data?.pages.flatMap((page) =>
      page.scans.map((scan) => [scan.id, scan] as const))).values(),
  ).sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || a.id.localeCompare(b.id));
  const health = useQuery({ queryKey: ["health"], queryFn: ({ signal }) => api.health(signal) });
  const [id, setId] = useState("");
  const [invalid, setInvalid] = useState(false);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState("");
  const [deleteStatus, setDeleteStatus] = useState("");
  const inFlightDelete = useRef<string | null>(null);
  const router = useRouter();

  const deleteMutation = useMutation({
    mutationFn: ({ scanId }: { scanId: string; owner: string | null; version: number }) =>
      api.deleteScan(scanId),
    onSuccess: async (_, { scanId, owner, version }) => {
      if (owner !== authSubject() || version !== authSessionVersion()) return;
      const normalized = scanId.toLowerCase();
      forgetScan(normalized, owner);
      await queryClient.cancelQueries({ queryKey: ["scan-job", owner, normalized] });
      await queryClient.cancelQueries({ queryKey: ["report", owner, normalized] });
      queryClient.removeQueries({ queryKey: ["scan-job", owner, normalized] });
      queryClient.removeQueries({ queryKey: ["report", owner, normalized] });
      await queryClient.invalidateQueries({ queryKey: historyKey(owner) });
      setPendingDeleteId(null);
      setDeleteError("");
      setDeleteStatus(`Deleted scan ${normalized}.`);
    },
    onError: (error, { owner, version }) => {
      if (owner !== authSubject() || version !== authSessionVersion()) return;
      setDeleteError(errorMessage(error));
    },
    onSettled: () => {
      inFlightDelete.current = null;
    },
  });

  function requestDelete(scanId: string, state: string) {
    if (isActiveState(state) || deleteMutation.isPending || inFlightDelete.current) return;
    setDeleteError("");
    setDeleteStatus("");
    setPendingDeleteId(scanId);
  }

  function closeDeleteDialog() {
    if (deleteMutation.isPending || inFlightDelete.current) return;
    setPendingDeleteId(null);
    setDeleteError("");
  }

  function confirmDelete() {
    if (!pendingDeleteId || deleteMutation.isPending || inFlightDelete.current) return;
    const owner = authSubject();
    if (!owner) return;
    setDeleteError("");
    inFlightDelete.current = pendingDeleteId;
    deleteMutation.mutate({ scanId: pendingDeleteId, owner, version: authSessionVersion() });
  }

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
          <div className="section-heading"><h2>{persistent ? "Scan history" : "Recent scans"}</h2><span>{persistent ? "Account" : "This session"}</span></div>
          {deleteStatus && <p className="delete-status" role="status">{deleteStatus}</p>}
          {history.isError && !history.data ? <p role="alert">Could not load scan history. <button type="button" onClick={() => void history.refetch()}>Retry</button></p> :
            history.isPending ? <p role="status">Loading scans…</p> :
            persistent ? <>
              {scans.length > 0 ? <ul className="run-list">{scans.map((scan) =>
                scan.state === "queued" || scan.state === "running"
                  ? <RecentScan key={scan.id} id={scan.id} deletingId={deleteMutation.isPending ? pendingDeleteId : null} onRequestDelete={requestDelete} />
                  : <ScanHistoryRow key={scan.id} id={scan.id} state={scan.state} deleting={deleteMutation.isPending && pendingDeleteId === scan.id} onRequestDelete={requestDelete} />,
              )}</ul> : <p className="recent-empty">{history.hasNextPage ? "No visible scans on the loaded pages." : "No scans in this account."}</p>}
              {history.hasNextPage && <button className="button button-secondary" type="button"
                disabled={history.isFetchingNextPage} onClick={() => void history.fetchNextPage()}>
                {history.isFetchNextPageError ? "Retry loading scans" : "Load more scans"}
              </button>}
            </> : recent.length ? <ul className="run-list">{recent.map((item) => <RecentScan key={item} id={item} deletingId={deleteMutation.isPending ? pendingDeleteId : null} onRequestDelete={requestDelete} />)}</ul> :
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
      <DeleteScanDialog
        scanId={pendingDeleteId}
        pending={deleteMutation.isPending}
        error={deleteError}
        onCancel={closeDeleteDialog}
        onConfirm={confirmDelete}
      />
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
  const idempotencyKey = useRef<string | null>(null);
  useEffect(() => () => activeUpload.current?.abort(), []);
  const limits = useQuery({ queryKey: ["upload-limits", authSubject()], queryFn: ({ signal }) => api.uploadLimits(signal) });
  const upload = useMutation({
    mutationFn: ({ file, signal, key }: { file: File; signal: AbortSignal; key: string; subject: string; version: number }) =>
      api.submit(file, setProgress, signal, key),
    onSuccess: (job, { subject, version }) => {
      if (subject !== authSubject() || version !== authSessionVersion()) return;
      idempotencyKey.current = null;
      rememberScan(job.id);
      void queryClient.invalidateQueries({ queryKey: historyKey(subject) });
      queryClient.setQueryData(jobKey(job.id), job);
      router.push(`/workspace/scans/${job.id}`);
    },
    onError: (error) => {
      if (error instanceof ApiError) {
        if (error.status === 413) void limits.refetch();
        if (![0, 401, 408, 429, 503].includes(error.status)) idempotencyKey.current = null;
      }
    },
    onSettled: () => { activeUpload.current = null; },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const subject = authSubject();
    if (!subject) return;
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
    if (!idempotencyKey.current) idempotencyKey.current = crypto.randomUUID();
    upload.mutate({
      file,
      signal: controller.signal,
      key: idempotencyKey.current,
      subject,
      version: authSessionVersion(),
    });
  }

  function choose(archive: File | null) {
    setFile(archive);
    setValidation("");
    idempotencyKey.current = null;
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
