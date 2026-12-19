import createClient from "openapi-fetch";
import type { components, paths } from "./api-schema";
import { accessToken, authSubject, restoreSession } from "./auth-client";

export type Job = components["schemas"]["JobStatus"];
export type Artifact = components["schemas"]["Artifact"];
export type Findings = components["schemas"]["FindingsResponse"];
export type FindingGuidance = components["schemas"]["FindingGuidanceResponse"];
export type Assessment = components["schemas"]["AssessmentResponse"];
export type Graph = components["schemas"]["GraphReport"];
export type JobState = components["schemas"]["JobState"];

const baseUrl = process.env.NEXT_PUBLIC_QYPHRA_API_URL || "http://127.0.0.1:8000";
const client = createClient<paths>({ baseUrl, cache: "no-store", credentials: "omit" });
const uploadPath = "/api/v1/scans" satisfies keyof paths;
const uploadUnavailable = "Could not reach the Qyphra upload API. Check the local API URL and allowed frontend origin.";

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) {
    super(message);
    this.name = "ApiError";
  }
}

const subjects = new WeakMap<Request, string>();
const authRequired = () => new ApiError("Sign in to access the scan workspace.", 401, "authentication_required");
client.use({
  async onRequest({ request, schemaPath }) {
    if (schemaPath === "/api/v1/health") return;
    const subject = authSubject();
    const token = await accessToken();
    if (!token || !subject || authSubject() !== subject) throw authRequired();
    request.headers.set("Authorization", `Bearer ${token}`);
    subjects.set(request, subject);
  },
  async onResponse({ request, response }) {
    const subject = subjects.get(request);
    if (response.status !== 401 || request.method !== "GET" || !subject || authSubject() !== subject) return;
    const refreshed = await restoreSession(true);
    if (!refreshed || refreshed.subject !== subject) return;
    const headers = new Headers(request.headers);
    headers.set("Authorization", `Bearer ${refreshed.accessToken}`);
    return fetch(new Request(request, { headers }));
  },
});

function serverMessage(body: unknown, fallback: string): string {
  const detail = body as Partial<components["schemas"]["ErrorResponse"]> | null | undefined;
  return typeof detail?.error?.message === "string" ? detail.error.message : fallback;
}

async function read<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result: Awaited<typeof request>;
  try {
    result = await request;
  } catch (error) {
    if (error instanceof ApiError || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ApiError("Could not reach the Qyphra API. Check that the local server is running.", 0);
  }
  if (result.response.ok && result.data !== undefined) return result.data;
  const detail = result.error as Partial<components["schemas"]["ErrorResponse"]> | undefined;
  throw new ApiError(serverMessage(result.error, "The API could not complete this request."), result.response.status, detail?.error?.code);
}

async function sendVoid(
  request: Promise<{ error?: unknown; response: Response }>,
): Promise<void> {
  let result: Awaited<typeof request>;
  try {
    result = await request;
  } catch (error) {
    if (error instanceof ApiError || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ApiError("Could not reach the Qyphra API. Check that the local server is running.", 0);
  }
  if (result.response.ok) return;
  const detail = result.error as Partial<components["schemas"]["ErrorResponse"]> | undefined;
  throw new ApiError(
    serverMessage(result.error, "The API could not complete this request."),
    result.response.status,
    detail?.error?.code,
  );
}

function byId(id: string, signal?: AbortSignal) {
  return { params: { path: { id } }, signal };
}

async function submit(
  file: File,
  onProgress: (percent: number | null) => void,
  signal: AbortSignal,
  idempotencyKey?: string,
): Promise<Job> {
  const subject = authSubject();
  const access = await accessToken();
  if (!access || !subject || authSubject() !== subject) throw authRequired();
  const errors: Record<number, string> = {
    403: "This frontend origin is blocked. Check QYPHRA_API_CORS_ORIGINS on the API server.",
    404: "The ZIP upload endpoint is unavailable. Check that the configured URL points to the Qyphra API.",
    408: "The upload timed out. Try a smaller ZIP or increase the local API upload timeout.",
    409: "This upload key was already used for a different archive. Select the archive and retry.",
    413: "The ZIP exceeds the API upload limit. Remove generated files or split the repository.",
    429: "The scan queue is full. Wait for an active scan to finish, then retry.",
    503: "Scan storage or queue is temporarily unavailable. Retry shortly.",
  };
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const request = new XMLHttpRequest();
    const abort = () => request.abort();
    request.addEventListener("loadend", () => signal.removeEventListener("abort", abort), { once: true });
    request.upload.addEventListener("progress", (event) => {
      onProgress(event.lengthComputable ? Math.min(100, Math.round(event.loaded * 100 / event.total)) : null);
    });
    request.upload.addEventListener("load", () => onProgress(100));
    request.addEventListener("error", () => reject(new ApiError(uploadUnavailable, 0)));
    request.addEventListener("abort", () => reject(new DOMException("The upload was canceled.", "AbortError")));
    request.addEventListener("load", () => {
      const body = request.response as Job | components["schemas"]["ErrorResponse"] | null;
      if (request.status === 202 && body && typeof body === "object" && "id" in body && validScanId(body.id)) {
        resolve(body);
        return;
      }
      const detail = body as Partial<components["schemas"]["ErrorResponse"]> | null;
      const fallback = errors[request.status] ?? "The API could not accept this ZIP. Check the archive and retry.";
      if (request.status === 401 && authSubject() === subject) void restoreSession(true);
      const message = [403, 404, 408, 429].includes(request.status) ? fallback : serverMessage(body, fallback);
      reject(new ApiError(message, request.status, detail?.error?.code));
    });
    request.open("POST", `${baseUrl.replace(/\/+$/, "")}${uploadPath}`);
    request.responseType = "json";
    request.setRequestHeader("Content-Type", "application/zip");
    request.setRequestHeader("Authorization", `Bearer ${access}`);
    if (idempotencyKey) request.setRequestHeader("Idempotency-Key", idempotencyKey);
    signal.addEventListener("abort", abort, { once: true });
    request.send(file);
  });
}

export const api = {
  health: (signal?: AbortSignal) => read(client.GET("/api/v1/health", { signal })),
  uploadLimits: (signal?: AbortSignal) => read(client.GET("/api/v1/upload-limits", { signal })),
  submit,
  scanHistory: (cursor?: string, signal?: AbortSignal) =>
    read(client.GET("/api/v1/scans", { params: { query: { cursor } }, signal })),
  job: (id: string, signal?: AbortSignal) => read(client.GET("/api/v1/scans/{id}", byId(id, signal))),
  deleteScan: (id: string, signal?: AbortSignal) =>
    sendVoid(client.DELETE("/api/v1/scans/{id}", byId(id, signal))),
  findings: (id: string, signal?: AbortSignal) =>
    read(client.GET("/api/v1/scans/{id}/findings", byId(id, signal))),
  guidance: (id: string, findingId: string, signal?: AbortSignal) =>
    read(client.GET("/api/v1/scans/{id}/findings/{finding_id}/guidance", {
      params: { path: { id, finding_id: findingId } }, signal,
    })),
  assessment: (id: string, signal?: AbortSignal) =>
    read(client.GET("/api/v1/scans/{id}/assessment", byId(id, signal))),
  graph: (id: string, signal?: AbortSignal) =>
    read(client.GET("/api/v1/scans/{id}/graph", byId(id, signal))),
  cbom: (id: string, signal?: AbortSignal) =>
    read(client.GET("/api/v1/scans/{id}/cbom", byId(id, signal))),
};

export const validScanId = (id: string) =>
  /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/i.test(id);

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "An unexpected error occurred.";
}
