"use client";

import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import gsap from "gsap";
import styles from "./landing.module.css";

const shots = [
  { name: "core", title: "Qyphra", truck: 0, lift: -.11, dolly: 8.7, roll: 0 },
  { name: "discover", title: "Map your cryptography", truck: -.83, lift: -.66, dolly: 9.35, roll: -.055 },
  { name: "assess", title: "Trace the risk", truck: .75, lift: -.5, dolly: 9.25, roll: .055 },
  { name: "evolve", title: "Plan for post-quantum", truck: -.6, lift: -.57, dolly: 8.95, roll: -.058 },
  { name: "explore", title: "Start with your source", truck: 0, lift: -.11, dolly: 8.45, roll: 0 },
];
const sceneSeconds = 3.55;
const rimCrossing = .57;

type CoreModule = typeof import("./core-scene");
let coreModulePromise: Promise<CoreModule> | undefined;

function loadCore(): Promise<CoreModule> {
  if (!coreModulePromise) {
    coreModulePromise = import("./core-scene").catch((error) => {
      coreModulePromise = undefined;
      throw error;
    });
  }
  return coreModulePromise;
}

if (typeof window !== "undefined" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
  void loadCore().catch(() => {});
}

function approachRim(progress: number) {
  // Carry a small forward drift before the steeper final approach.
  return progress * (.12 + .88 * progress ** 3);
}

export function Experience({ children }: { children: ReactNode }) {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const step = useRef<(offset: number) => void>(() => {});
  const touch = useRef<{ id: number; x: number; y: number } | null>(null);
  const [active, setActive] = useState(0);

  useEffect(() => {
    const container = root.current;
    const display = stage.current;
    const surface = canvas.current;
    if (!container || !display || !surface) return;

    const panels = Array.from(container.querySelectorAll<HTMLElement>("[data-slide]"));
    const content = panels.map((panel) => panel.querySelector<HTMLElement>("[data-copy]")).filter((el) => el !== null);
    const glyphs = Array.from(display.querySelectorAll<HTMLElement>("[data-glyph]"));
    const wordmark = container.querySelector<HTMLElement>("[data-core-wordmark]");
    const { truck, lift, dolly, roll } = shots[0];
    const camera = { beat: 0, truck, lift, dolly, roll, dive: 0 };
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const pace = { rate: 1 };
    let playhead = 0;
    let velocity = 0;
    let current = 0;
    let target = 0;
    let playback: gsap.core.Tween | undefined;
    let entrance: gsap.core.Tween | undefined;
    let titleIntroduced = false;
    let simulation: ReturnType<typeof import("./core-scene").createCore> = null;
    let generation = 0;

    function sync() {
      const index = Math.round(camera.beat);
      if (index !== current) {
        current = index;
        if (display) display.dataset.beat = shots[index].name;
        for (let i = 0; i < panels.length; i++) {
          panels[i].inert = i !== index;
          panels[i].setAttribute("aria-hidden", String(i !== index));
        }
        setActive(index);
      }
      if (!simulation) return;
      simulation.state.stage = camera.beat;
      simulation.state.truck = camera.truck;
      simulation.state.lift = camera.lift;
      simulation.state.dolly = camera.dolly;
      simulation.state.roll = camera.roll;
      simulation.state.dive = camera.dive;
      simulation.wake();
    }

    const timeline = gsap.timeline({ paused: true, onUpdate: sync });
    gsap.set(panels.slice(1), { opacity: 0 });
    gsap.set(content.slice(1), { y: 18 });
    for (let i = 1; i < shots.length; i++) {
      const { truck, lift, dolly, roll } = shots[i];
      const at = i - 1;
      timeline.to(camera, { beat: i, duration: 1, ease: "none" }, at)
        .to(panels[i - 1], { opacity: 0, duration: .5, ease: "sine.inOut" }, at + .08)
        .to(content[i - 1], { y: -15, duration: .52, ease: "sine.inOut" }, at + .08)
        .to(panels[i], { opacity: 1, duration: .56, ease: "sine.inOut" }, at + .37)
        .to(content[i], { y: 0, duration: .58, ease: "sine.out" }, at + .37);
      if (i === 1) {
        timeline.to(camera, { truck: 0, lift: .19, dolly: 3.85, roll: -.10, duration: rimCrossing, ease: approachRim }, at)
          .to(camera, { dive: 1, duration: rimCrossing, ease: "power3.in" }, at)
          .to(camera, { truck, lift, dolly, roll, dive: 0, duration: 1 - rimCrossing, ease: "power2.out" }, at + rimCrossing);
      } else {
        timeline.to(camera, { truck, lift, dolly, roll, duration: 1, ease: "sine.inOut" }, at);
      }
    }

    const easePace = gsap.quickTo(pace, "rate", {
      duration: .32,
      ease: "sine.inOut",
      onUpdate: () => { playback?.timeScale(pace.rate); },
    });
    function nudge(strength: number) {
      easePace(1 + .115 * gsap.utils.clamp(0, 1, strength));
    }

    function change(offset: number, strength = 0) {
      const moving = playhead !== target;
      const reversing = moving && offset * (target - playhead) < 0;
      if (moving && !reversing) {
        if (strength) nudge(strength);
        return;
      }
      const next = gsap.utils.clamp(0, shots.length - 1, reversing
        ? offset < 0 ? Math.floor(playhead) : Math.ceil(playhead)
        : target + offset);
      if (next === target) return;
      const start = playhead;
      const distance = next - start;
      const duration = Math.max(.48, Math.abs(distance) * sceneSeconds);
      // Carry the current velocity through reversal without overshooting the active segment.
      const tangentLimit = (velocity * distance < 0 ? Math.abs(target - start) * 4.8 : Math.abs(distance) * 2.8);
      const tangent = Math.sign(velocity) * Math.min(Math.abs(velocity) * duration / pace.rate, tangentLimit);
      target = next;
      playback?.kill();
      if (preference.matches) {
        playhead = next;
        velocity = 0;
        timeline.time(next);
        return;
      }
      const clock = { progress: 0 };
      playback = gsap.to(clock, {
        progress: 1,
        duration,
        ease: "none",
        onUpdate: () => {
          const t = clock.progress;
          const remaining = 1 - t;
          playhead = start + distance * t * t * (3 - 2 * t) + tangent * t * remaining * remaining;
          velocity = (6 * t * remaining * distance + remaining * (1 - 3 * t) * tangent) * pace.rate / duration;
          timeline.time(playhead);
        },
        onComplete: () => {
          playhead = next;
          velocity = 0;
          easePace(1);
        },
      }).timeScale(pace.rate);
      nudge(strength);
    }
    step.current = change;

    function motionPreference() {
      const request = ++generation;
      if (preference.matches) {
        playback?.kill();
        entrance?.kill();
        titleIntroduced = true;
        if (display) delete display.dataset.wordmark;
        timeline.time(target);
        playhead = target;
        velocity = 0;
        if (simulation) {
          simulation.state.titleIntro = 1;
          simulation.suspend(true);
        }
        return;
      }
      if (simulation) {
        simulation.suspend(false);
        sync();
        return;
      }
      void loadCore().then(({ createCore }) => {
        if (generation !== request || !surface || !display) return;
        simulation = createCore(surface, display, glyphs, wordmark, (fallbackVisible) => {
          if (!simulation) return;
          if (titleIntroduced || fallbackVisible || playhead > .02) {
            simulation.state.titleIntro = 1;
            titleIntroduced = true;
            return;
          }
          titleIntroduced = true;
          entrance = gsap.to(simulation.state, {
            titleIntro: 1,
            duration: 1.9,
            ease: "sine.inOut",
            onUpdate: () => simulation?.wake(),
          });
        });
        if (!simulation) {
          display.dataset.scene = "fallback";
          delete display.dataset.wordmark;
        }
        sync();
      }).catch(() => {
        if (!display) return;
        display.dataset.scene = "fallback";
        delete display.dataset.wordmark;
      });
    }
    motionPreference();
    preference.addEventListener("change", motionPreference);
    const keyboard = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.defaultPrevented) return;
      const source = event.target;
      if (source instanceof HTMLElement && source.closest("input, textarea, select, [contenteditable]")) return;
      const direction = ["ArrowLeft", "ArrowUp", "PageUp"].includes(event.key) ? -1
        : ["ArrowRight", "ArrowDown", "PageDown"].includes(event.key) ? 1 : 0;
      if (!direction) return;
      event.preventDefault();
      if (!event.repeat) change(direction);
    };
    document.addEventListener("keydown", keyboard);

    let lastWheel = -Infinity;
    let wheelDirection = 0;
    let wheelDistance = 0;
    const wheel = (event: WheelEvent) => {
      if (event.ctrlKey || event.metaKey || event.defaultPrevented) return;
      const axis = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
      if (!axis) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? container.clientHeight : 1;
      const delta = axis * unit;
      const direction = Math.sign(delta);
      const now = performance.now();
      if (now - lastWheel > 180) {
        wheelDistance = 0;
        wheelDirection = 0;
      }
      lastWheel = now;
      if (direction === wheelDirection) {
        wheelDistance = 0;
        if (direction * (target - playhead) > .015 && Math.abs(delta) > 24) nudge(Math.abs(delta) / 110);
        return;
      }
      wheelDistance += delta;
      if (Math.abs(wheelDistance) >= 42) {
        wheelDirection = Math.sign(wheelDistance);
        const strength = Math.abs(wheelDistance) / 110;
        wheelDistance = 0;
        change(wheelDirection, strength);
      }
    };
    document.addEventListener("wheel", wheel, { passive: false });

    const magnetic = gsap.matchMedia();
    magnetic.add("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)", () => {
      const listener = new AbortController();
      for (const anchor of container.querySelectorAll<HTMLElement>("[data-magnetic]")) {
        const inner = anchor.firstElementChild;
        if (!inner) continue;
        const options = { duration: .34, ease: "power3.out" };
        const moveX = gsap.quickTo(inner, "x", options);
        const moveY = gsap.quickTo(inner, "y", options);
        anchor.addEventListener("pointermove", (event) => {
          if (event.pointerType === "touch") return;
          const bounds = anchor.getBoundingClientRect();
          moveX((event.clientX - bounds.left - bounds.width / 2) * .15);
          moveY((event.clientY - bounds.top - bounds.height / 2) * .2);
        }, { signal: listener.signal });
        const reset = () => { moveX(0); moveY(0); };
        anchor.addEventListener("pointerleave", reset, { signal: listener.signal });
        anchor.addEventListener("pointercancel", reset, { signal: listener.signal });
      }
      return () => listener.abort();
    });
    return () => {
      generation++;
      step.current = () => {};
      playback?.kill();
      entrance?.kill();
      easePace.tween.kill();
      timeline.kill();
      simulation?.dispose();
      preference.removeEventListener("change", motionPreference);
      document.removeEventListener("keydown", keyboard);
      document.removeEventListener("wheel", wheel);
      magnetic.revert();
    };
  }, []);

  function startSwipe(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType !== "touch" || !event.isPrimary || (event.target as HTMLElement).closest("button, a")) return;
    touch.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function finishSwipe(event: PointerEvent<HTMLDivElement>) {
    const start = touch.current;
    touch.current = null;
    if (!start || start.id !== event.pointerId) return;
    const x = event.clientX - start.x;
    const y = event.clientY - start.y;
    const distance = Math.abs(y) > Math.abs(x) ? y : x;
    if (Math.abs(distance) >= 45) step.current(distance < 0 ? 1 : -1);
  }

  return (
    <div ref={root} className={styles.landing} role="region" aria-label="The cryptographic core" aria-describedby="conceptual-scene"
      onPointerDown={startSwipe} onPointerUp={finishSwipe} onPointerCancel={() => { touch.current = null; }}>
      <div ref={stage} className={styles.stage} data-core-stage="" data-beat="core" data-scene="pending" data-wordmark="pending" aria-hidden="true">
        <canvas ref={canvas} />
        {["0x7F", "A3", "⊕", "0B"].map((glyph) => <span key={glyph} className={styles.glyph} data-glyph="">{glyph}</span>)}
      </div>
      <div className={styles.story}>{children}</div>
      <span id="conceptual-scene" className="sr-only">Conceptual cryptographic illustrations. Use the wheel, swipe, or press the arrow keys to change scenes.</span>
      <span className="sr-only" role="status">{shots[active].title}</span>
    </div>
  );
}
