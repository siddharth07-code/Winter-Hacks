"use client";

import { useLayoutEffect, useRef } from "react";
import gsap from "gsap";

const motion = "(prefers-reduced-motion: reduce)";

export function useReportArrival(available: boolean) {
  const section = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const list = section.current?.querySelector("ul");
    if (!available || !list || matchMedia(motion).matches) return;
    const media = gsap.matchMedia();
    media.add("(prefers-reduced-motion: no-preference)", () => {
      gsap.from(list.children, { y: 9, opacity: 0, duration: .29, stagger: .042, ease: "power2.out", clearProps: "opacity,transform" });
    });
    return () => media.revert();
  }, [available]);
  return section;
}

