"use client";

import { useEffect, type ReactNode } from "react";
import { useAnimate } from "motion/react";

export function Enter({ children }: { children: ReactNode }) {
  const [scope, animate] = useAnimate<HTMLDivElement>();
  useEffect(() => {
    const element = scope.current;
    if (!element || !window.matchMedia("(prefers-reduced-motion: no-preference)").matches) return;
    const playback = animate(element, { y: [6, 0] }, { duration: 0.25 });
    return () => { playback.cancel(); };
  }, [animate, scope]);
  return <div ref={scope}>{children}</div>;
}
