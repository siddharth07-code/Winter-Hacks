import createClient from "openapi-fetch";
import type { components, paths } from "./api-schema";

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
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

function serverMessage(body: unknown, fallback: string): string {
  const detail = body as Partial<components["schemas"]["ErrorResponse"]> | null | undefined;
  return typeof detail?.error?.message === "string" ? detail.error.message : fallback;
}

async function read<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result: Awaited<typeof request>;
  try {
    result = await request;
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error;
    throw new ApiError("Could not reach the Qyphra API. Check that the local server is running.", 0);
  }
  if (result.response.ok && result.data !== undefined) return result.data;
  throw new ApiError(serverMessage(result.error, "The API could not complete this request."), result.response.status);
}

function byId(id: string, signal?: AbortSignal) {
  return { params: { path: { id } }, signal };
}

function submit(file: File, onProgress: (percent: number | null) => void, signal: AbortSignal): Promise<Job> {
  const errors: Record<number, string> = {
    403: "This frontend origin is blocked. Check QYPHRA_API_CORS_ORIGINS on the API server.",
    404: "The ZIP upload endpoint is unavailable. Check that the configured URL points to the Qyphra API.",
    408: "The upload timed out. Try a smaller ZIP or increase the local API upload timeout.",
    413: "The ZIP exceeds the API upload limit. Remove generated files or split the repository.",
    429: "The scan queue is full. Wait for an active scan to finish, then retry.",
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
      const fallback = errors[request.status] ?? "The API could not accept this ZIP. Check the archive and retry.";
      const message = [403, 404, 408, 429].includes(request.status) ? fallback : serverMessage(body, fallback);
      reject(new ApiError(message, request.status));
    });
    request.open("POST", `${baseUrl.replace(/\/+$/, "")}${uploadPath}`);
    request.responseType = "json";
    request.setRequestHeader("Content-Type", "application/zip");
    signal.addEventListener("abort", abort, { once: true });
    request.send(file);
  });
}

export const api = {
  health: (signal?: AbortSignal) => read(client.GET("/api/v1/health", { signal })),
  uploadLimits: (signal?: AbortSignal) => read(client.GET("/api/v1/upload-limits", { signal })),
  submit,
  job: (id: string, signal?: AbortSignal) => read(client.GET("/api/v1/scans/{id}", byId(id, signal))),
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
