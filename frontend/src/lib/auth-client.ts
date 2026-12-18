"use client";

import { useSyncExternalStore } from "react";

type Session = { subject: string; expiresAt: number; accessToken: string };
type AuthState = { status: "idle" | "signed-in" | "signed-out" | "error"; session: Session | null };
const initial: AuthState = { status: "idle", session: null };
let state = initial;
let pending: Promise<Session | null> | undefined;
let generation = 0;
const listeners = new Set<() => void>();
const signoutChannel = typeof window !== "undefined" && typeof BroadcastChannel !== "undefined" ?
  new BroadcastChannel("qyphra-auth") : null;

function publish(next: AuthState) {
  if (state.session && state.session.subject !== next.session?.subject) {
    if (next.session) generation++;
    window.dispatchEvent(new CustomEvent("qyphra.clear-private-session", { detail: state.session.subject }));
  }
  state = next;
  listeners.forEach((listener) => listener());
}

function reset() {
  generation++;
  pending = undefined;
  publish({ status: "signed-out", session: null });
}

signoutChannel?.addEventListener("message", ({ data }) => {
  if (data === "signed-out") reset();
  else if (data?.type === "signed-in" && state.session && data.subject !== state.session.subject) {
    reset();
    void restoreSession();
  }
});

export function announceSignIn(subject: string) {
  signoutChannel?.postMessage({ type: "signed-in", subject });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export const useAuth = () => useSyncExternalStore(subscribe, () => state, () => initial);
export const authSubject = () => state.session?.subject ?? null;
export const authSessionVersion = () => generation;

async function serialize<T>(action: () => Promise<T>): Promise<T> {
  return navigator.locks ? await navigator.locks.request("qyphra-cognito-session", action) : action();
}

export function restoreSession(force = false): Promise<Session | null> {
  if (pending) return pending;
  const revision = generation;
  const current = state.session;
  const request = serialize(async () => {
    if (revision !== generation) return null;
    try {
      const response = await fetch("/api/auth/session", {
        method: "POST",
        cache: "no-store",
        headers: force ? { "X-Qyphra-Refresh": "1" } : undefined,
        signal: AbortSignal.timeout(15_000),
      });
      if (revision !== generation) return null;
      if (response.status === 401) {
        reset();
        return null;
      }
      if (!response.ok) throw new Error("Session restoration failed");
      const session: Session = await response.json();
      if (revision !== generation) return null;
      if (!session.subject || !session.accessToken || !(session.expiresAt > Date.now())) {
        throw new Error("Invalid session");
      }
      publish({ status: "signed-in", session });
      return session;
    } catch {
      if (revision === generation) {
        const reusable = !force && current && current.expiresAt > Date.now();
        publish(reusable ? { status: "signed-in", session: current } : { status: "error", session: null });
      }
      return null;
    }
  }).finally(() => { if (pending === request) pending = undefined; });
  pending = request;
  return request;
}

export async function accessToken() {
  if (state.session && state.session.expiresAt > Date.now() + 30_000) return state.session.accessToken;
  if (state.status !== "signed-in") return null;
  const refreshed = await restoreSession();
  return refreshed?.accessToken ??
    (state.session && state.session.expiresAt > Date.now() ? state.session.accessToken : null);
}

export async function signOut() {
  reset();
  try {
    const response = await serialize(() => fetch("/api/auth/logout", {
      method: "POST", cache: "no-store", signal: AbortSignal.timeout(8000),
    }));
    if (!response.ok) throw new Error("Sign-out unavailable");
    signoutChannel?.postMessage("signed-out");
    const { logoutUrl } = await response.json() as { logoutUrl: string };
    window.location.assign(logoutUrl);
  } catch {
    publish({ status: "error", session: null });
    throw new Error("Local private state cleared. Try signing out again to end the session.");
  }
}
