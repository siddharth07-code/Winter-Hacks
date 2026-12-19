"use client";

import { useSyncExternalStore } from "react";
import { queryOptions, useQuery } from "@tanstack/react-query";
import { api, ApiError, validScanId, type JobState } from "./api";
import { authSessionVersion, authSubject } from "./auth-client";

const recentKey = "qyphra.recent-scans.v1";
const expiredKey = "qyphra.expired-scans.v1";
const changed = "qyphra.scan-history";
const cacheWindow = 5 * 60_000;
const sessionFallback = new Map<string, string>();

function listen(callback: () => void) {
  window.addEventListener(changed, callback);
  return () => window.removeEventListener(changed, callback);
}

function readSession(key: string) {
  const fallback = sessionFallback.get(key);
  if (fallback !== undefined) return fallback;
  try {
    return window.sessionStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

function writeSession(key: string, value: string) {
  try {
    window.sessionStorage.setItem(key, value);
    sessionFallback.delete(key);
  } catch {
    sessionFallback.set(key, value);
  }
}

const emptySnapshot = () => "";
const scoped = (key: string, subject = authSubject()) => `${key}:${subject ?? ""}`;
const recentSnapshot = () => readSession(scoped(recentKey));
const expiredSnapshot = () => readSession(scoped(expiredKey));
const scanIds = (value: string) => value.split(",").filter(validScanId).map((id) => id.toLowerCase());

export function rememberScan(id: string) {
  id = id.toLowerCase();
  if (!validScanId(id) || scanIds(expiredSnapshot()).includes(id)) return;
  const recent = scanIds(recentSnapshot()).filter((value) => value !== id);
  writeSession(scoped(recentKey), [id, ...recent].slice(0, 5).join(","));
  window.dispatchEvent(new Event(changed));
}

function expireScan(id: string, subject: string | null) {
  if (!subject || subject !== authSubject()) return;
  const normalized = id.toLowerCase();
  const expired = scanIds(expiredSnapshot()).filter((value) => value !== normalized);
  writeSession(scoped(expiredKey), [normalized, ...expired].slice(0, 32).join(","));
  writeSession(scoped(recentKey), scanIds(recentSnapshot()).filter((value) => value !== normalized).join(","));
  window.dispatchEvent(new Event(changed));
}

export function forgetScan(id: string, subject: string | null = authSubject()) {
  if (!validScanId(id)) return;
  expireScan(id, subject);
}

export function clearScanHistory(subject: string) {
  for (const key of [scoped(recentKey, subject), scoped(expiredKey, subject), recentKey, expiredKey]) {
    sessionFallback.delete(key);
    try { window.sessionStorage.removeItem(key); } catch { /* Storage may be blocked. */ }
  }
}

export function useRecentScans() {
  return scanIds(useSyncExternalStore(listen, recentSnapshot, emptySnapshot));
}

export const jobKey = (id: string) => ["scan-job", authSubject(), id.toLowerCase()] as const;

export const inProgress = (state: JobState) => state === "queued" || state === "running";

async function scanRequest<T>(id: string, fetch: (id: string) => Promise<T>) {
  const subject = authSubject();
  const version = authSessionVersion();
  try {
    return await fetch(id);
  } catch (error) {
    if (version === authSessionVersion() && error instanceof ApiError &&
        error.status === 404 && error.code === "scan_not_found") expireScan(id, subject);
    throw error;
  }
}

export function scanReportOptions<T>(id: string, artifact: string, fetch: (id: string) => Promise<T>, ...suffix: string[]) {
  const scanId = id.toLowerCase();
  return queryOptions({
    queryKey: ["report", authSubject(), scanId, artifact, ...suffix],
    // Retain in-flight GETs across observer remounts so later observers can share them.
    queryFn: () => scanRequest(scanId, fetch),
    staleTime: Infinity,
    gcTime: cacheWindow,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
}

export function useJob(id: string) {
  const scanId = id.toLowerCase();
  const savedExpired = useSyncExternalStore<string | null>(listen, expiredSnapshot, () => null);
  const expired = savedExpired !== null && scanIds(savedExpired).includes(scanId);
  const query = useQuery({
    queryKey: jobKey(scanId),
    queryFn: () => scanRequest(scanId, api.job),
    enabled: savedExpired !== null && validScanId(scanId) && !expired,
    gcTime: cacheWindow,
    staleTime: ({ state }) => state.data && !inProgress(state.data.state) ? cacheWindow : 0,
    refetchInterval: ({ state }) => !expired && state.data && inProgress(state.data.state) ? 1200 : false,
    refetchOnWindowFocus: ({ state }) => !state.data || inProgress(state.data.state) || state.status === "error",
    refetchOnReconnect: ({ state }) => !state.data || inProgress(state.data.state) || state.status === "error",
  });
  return { query, expired };
}
