"use client";

import { memo, useEffect, useRef } from "react";
import gsap from "gsap";
import styles from "./about.module.css";

const SECTION_COUNT = 29;
const SAMPLE_COUNT = 88;
const TAU = Math.PI * 2;

interface SurfaceTables {
  vValues: Float32Array;
  uValues: Float32Array;
  envelopes: Float32Array;
  sinA: Float32Array;
  cosA: Float32Array;
  sinB: Float32Array;
  cosB: Float32Array;
}

// Precompute spatial trig terms so animation frames need only phase trig + multiply-adds.
function createSurfaceTables(): SurfaceTables {
  const total = SECTION_COUNT * SAMPLE_COUNT;
  const vValues = new Float32Array(SECTION_COUNT);
  const uValues = new Float32Array(SAMPLE_COUNT);
  const envelopes = new Float32Array(SAMPLE_COUNT);
  const sinA = new Float32Array(total);
  const cosA = new Float32Array(total);
  const sinB = new Float32Array(total);
  const cosB = new Float32Array(total);

  for (let p = 0; p < SAMPLE_COUNT; p++) {
    const u = p / (SAMPLE_COUNT - 1);
    uValues[p] = u;
    const edgeTaper = Math.sin(Math.PI * u);
    envelopes[p] = Math.pow(edgeTaper, 0.92);
  }

  for (let s = 0; s < SECTION_COUNT; s++) {
    const v = s / (SECTION_COUNT - 1);
    vValues[s] = v;
    const rowOffset = s * SAMPLE_COUNT;
    for (let p = 0; p < SAMPLE_COUNT; p++) {
      const u = uValues[p];
      const idx = rowOffset + p;
      const argA = u * 7.5 + v * 3.4;
      const argB = u * 3.1 - v * 4.8;
      sinA[idx] = Math.sin(argA);
      cosA[idx] = Math.cos(argA);
      sinB[idx] = Math.sin(argB);
      cosB[idx] = Math.cos(argB);
    }
  }

  return { vValues, uValues, envelopes, sinA, cosA, sinB, cosB };
}

const TABLES = createSurfaceTables();

function parseHexToRgb(hex: string): [number, number, number] {
  const clean = hex.trim().replace("#", "");
  if (clean.length === 6) {
    const num = Number.parseInt(clean, 16);
    if (!Number.isNaN(num)) {
      return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
    }
  }
  return [53, 217, 160];
}

export const HeroWave = memo(function HeroWave() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const [r, g, b] = parseHexToRgb(getComputedStyle(canvas).getPropertyValue("--metal") || "#35d9a0");
    const majorStroke = `rgba(${r}, ${g}, ${b}, 0.84)`;
    const minorStroke = `rgba(${r}, ${g}, ${b}, 0.34)`;

    // Keep state outside React so viewport resizes and parent updates never reset motion.
    const state = { phase: 0.7, entrance: 1 };
    let width = 0;
    let height = 0;
    let currentDpr = 0;
    let visible = true;

    const xCoords = new Float32Array(SAMPLE_COUNT);
    const yCoords = new Float32Array(SAMPLE_COUNT);

    const draw = () => {
      if (!width || !height) return;
      ctx.clearRect(0, 0, width, height);
      ctx.globalAlpha = state.entrance;

      // Analytically bounded vertical envelope: y in [0.04*H, 0.96*H] prevents clipping.
      const padX = Math.max(24, width * 0.035);
      const spanX = width + padX * 2;
      const baseTop = height * 0.34;
      const vSpread = height * 0.32;
      const amp1 = height * 0.165;
      const amp2 = height * 0.135;

      const cosP1 = Math.cos(state.phase);
      const sinP1 = Math.sin(state.phase);
      const cosP2 = Math.cos(-state.phase);
      const sinP2 = Math.sin(-state.phase);

      for (let p = 0; p < SAMPLE_COUNT; p++) {
        xCoords[p] = -padX + TABLES.uValues[p] * spanX;
      }

      for (let s = 0; s < SECTION_COUNT; s++) {
        const v = TABLES.vValues[s];
        const rowOffset = s * SAMPLE_COUNT;
        const baseline = baseTop + vSpread * v;

        for (let p = 0; p < SAMPLE_COUNT; p++) {
          const idx = rowOffset + p;
          const env = TABLES.envelopes[p];
          const wave1 = TABLES.sinA[idx] * cosP1 + TABLES.cosA[idx] * sinP1;
          const wave2 = TABLES.sinB[idx] * cosP2 + TABLES.cosB[idx] * sinP2;
          yCoords[p] = baseline + env * (amp1 * wave1 + amp2 * wave2);
        }

        ctx.beginPath();
        ctx.moveTo(xCoords[0], yCoords[0]);
        for (let p = 1; p < SAMPLE_COUNT - 1; p++) {
          const midX = (xCoords[p] + xCoords[p + 1]) * 0.5;
          const midY = (yCoords[p] + yCoords[p + 1]) * 0.5;
          ctx.quadraticCurveTo(xCoords[p], yCoords[p], midX, midY);
        }
        const last = SAMPLE_COUNT - 1;
        ctx.lineTo(xCoords[last], yCoords[last]);

        const isMajor = s % 7 === 0;
        ctx.strokeStyle = isMajor ? majorStroke : minorStroke;
        ctx.lineWidth = isMajor ? 1.05 : 0.72;
        ctx.stroke();
      }

      ctx.globalAlpha = 1;
    };

    const updateSize = () => {
      const rect = canvas.getBoundingClientRect();
      const nextWidth = Math.max(240, Math.round(rect.width));
      const nextHeight = Math.max(160, Math.round(rect.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (nextWidth === width && nextHeight === height && dpr === currentDpr) return;
      width = nextWidth;
      height = nextHeight;
      currentDpr = dpr;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw();
    };

    updateSize();

    const resizeObserver = new ResizeObserver(updateSize);
    resizeObserver.observe(canvas);

    const media = gsap.matchMedia();
    let introTween: gsap.core.Tween | undefined;
    let waveTween: gsap.core.Tween | undefined;

    const syncPlayback = () => {
      const shouldPause = !visible || document.hidden;
      introTween?.paused(shouldPause);
      waveTween?.paused(shouldPause);
    };

    const intersectionObserver = new IntersectionObserver(
      ([entry]) => {
        visible = entry.isIntersecting;
        syncPlayback();
      },
      { threshold: 0.02 },
    );
    intersectionObserver.observe(canvas);
    document.addEventListener("visibilitychange", syncPlayback);

    media.add("(prefers-reduced-motion: no-preference)", () => {
      state.entrance = 0.01;
      introTween = gsap.to(state, {
        entrance: 1,
        duration: 1.15,
        ease: "power2.out",
      });

      // Exact 2*PI cycle guarantees a mathematically seamless wrap at the loop seam.
      waveTween = gsap.to(state, {
        phase: state.phase + TAU,
        duration: 26,
        ease: "none",
        repeat: -1,
        onUpdate: draw,
      });

      syncPlayback();

      return () => {
        introTween?.kill();
        introTween = undefined;
        waveTween?.kill();
        waveTween = undefined;
      };
    });

    // Static fallback when reduced motion is active.
    media.add("(prefers-reduced-motion: reduce)", () => {
      state.entrance = 1;
      draw();
    });

    return () => {
      document.removeEventListener("visibilitychange", syncPlayback);
      intersectionObserver.disconnect();
      resizeObserver.disconnect();
      media.revert();
    };
  }, []);

  return <canvas ref={canvasRef} className={styles.heroWave} aria-hidden="true" />;
});
