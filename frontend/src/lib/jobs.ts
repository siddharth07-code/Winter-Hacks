"use client";

import { useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, validScanId, type JobState } from "./api";

const recentKey = "qyphra.recent-scans.v1";

function listen(callback: () => void) {
  window.addEventListener(recentKey, callback);
  return () => window.removeEventListener(recentKey, callback);
}

function snapshot() {
  try {
    return window.sessionStorage.getItem(recentKey) || "";
  } catch {
    return "";
  }
}

export function rememberScan(id: string) {
  if (!validScanId(id)) return;
  try {
    const recent = snapshot().split(",").filter((value) => value !== id && validScanId(value));
    window.sessionStorage.setItem(recentKey, [id, ...recent].slice(0, 5).join(","));
    window.dispatchEvent(new Event(recentKey));
  } catch {
    return;
  }
}

export function useRecentScans() {
  return useSyncExternalStore(listen, snapshot, () => "").split(",").filter(validScanId);
}

export const jobKey = (id: string) => ["scan-job", id] as const;

export const inProgress = (state: JobState) => state === "queued" || state === "running";

export function useJob(id: string) {
  return useQuery({
    queryKey: jobKey(id),
    queryFn: ({ signal }) => api.job(id, signal),
    enabled: validScanId(id),
    refetchInterval: ({ state }) =>
      state.status === "success" && state.data && inProgress(state.data.state) ? 1200 : false,
  });
}
