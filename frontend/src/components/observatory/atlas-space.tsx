"use client";

import { useEffect, useEffectEvent, useRef } from "react";
import { createUniverse, type UniverseData } from "./universe-engine";

export function AtlasSpace({ data, cameraKey, reset, active, onSelect, onRoute, onUnavailable }: {
  data: UniverseData; cameraKey: string; reset: number; active: boolean;
  onSelect: (id: string) => void; onRoute: (id: string) => void; onUnavailable: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const scene = useRef<ReturnType<typeof createUniverse>>(null);
  const select = useEffectEvent(onSelect);
  const route = useEffectEvent(onRoute);
  const unavailable = useEffectEvent(onUnavailable);

  useEffect(() => {
    const target = host.current;
    if (!target) return;
    try {
      const view = createUniverse(target, select, route);
      if (!view) { unavailable(); return; }
      scene.current = view;
      const canvas = target.querySelector("canvas");
      const lost = () => unavailable();
      canvas?.addEventListener("webglcontextlost", lost);
      return () => {
        canvas?.removeEventListener("webglcontextlost", lost);
        view.dispose();
        scene.current = null;
      };
    } catch {
      unavailable();
    }
  }, []);
  useEffect(() => { scene.current?.show(active); }, [active]);
  useEffect(() => { scene.current?.setData(data, cameraKey); }, [data, cameraKey]);
  useEffect(() => { if (reset) scene.current?.fit(); }, [reset]);

  return <div className="atlas-spatial" ref={host} hidden={!active} />;
}
