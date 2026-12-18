"use client";

import { useEffect, useState, type ReactNode } from "react";
import { MotionConfig } from "motion/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/lib/api";
import { restoreSession, useAuth } from "@/lib/auth-client";
import { clearScanHistory } from "@/lib/jobs";

export function Providers({ children }: { children: ReactNode }) {
  const { session } = useAuth();
  const [queryClient] = useState(() => new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 0,
        gcTime: 60_000,
        retry: (count, error) =>
          count < 1 && error instanceof ApiError && (error.status === 0 || error.status >= 500),
      },
    },
  }));
  useEffect(() => {
    const clear = (event: Event) => {
      queryClient.clear();
      clearScanHistory((event as CustomEvent<string>).detail);
    };
    window.addEventListener("qyphra.clear-private-session", clear);
    return () => window.removeEventListener("qyphra.clear-private-session", clear);
  }, [queryClient]);
  useEffect(() => {
    if (!session) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      const updated = await restoreSession();
      if (!cancelled && !updated && session.expiresAt > Date.now()) {
        timer = setTimeout(refresh, Math.min(5000, session.expiresAt - Date.now() + 100));
      }
    };
    timer = setTimeout(refresh, Math.max(1000, session.expiresAt - Date.now() - 45_000));
    return () => { cancelled = true; clearTimeout(timer); };
  }, [session]);
  return (
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">{children}</MotionConfig>
    </QueryClientProvider>
  );
}
