"use client";

import { memo, useEffect, useRef } from "react";
import gsap from "gsap";
import styles from "./about.module.css";

const TAU = Math.PI * 2;

export const HeroWave = memo(function HeroWave() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const state = { phase: 0.4, entrance: 1 };
    let width = 0;
    let height = 0;
    let currentDpr = 0;
    let visible = true;

    const draw = () => {
      if (!width || !height) return;
      ctx.clearRect(0, 0, width, height);

      const { phase, entrance } = state;
      const compact = width < 520;
      const cols = compact ? 15 : 22;
      const rows = compact ? 10 : 14;

      const cx = width * 0.54;
      const cy = height * 0.51;
      const spanX = width * 1.02;
      const spanY = height * 0.84;

      // 1. Subtle cinematic atmospheric glow tracking the travelling quantum crest.
      const glowX = cx + Math.sin(phase) * width * 0.14;
      const glowY = cy + Math.cos(phase) * height * 0.06;
      const ambient = ctx.createRadialGradient(
        glowX,
        glowY,
        0,
        glowX,
        glowY,
        Math.max(width, height) * 0.46,
      );
      ambient.addColorStop(0, `rgba(117, 216, 184, ${(0.11 * entrance).toFixed(3)})`);
      ambient.addColorStop(0.42, `rgba(216, 183, 125, ${(0.055 * entrance).toFixed(3)})`);
      ambient.addColorStop(1, "rgba(12, 17, 16, 0)");
      ctx.fillStyle = ambient;
      ctx.fillRect(0, 0, width, height);

      // Project a sweeping curved 3D module-lattice manifold.
      const pts: { x: number; y: number; alpha: number; wave: number; focus: number }[][] = [];
      for (let r = 0; r < rows; r++) {
        const v = r / (rows - 1) - 0.5;
        const rowPts: { x: number; y: number; alpha: number; wave: number; focus: number }[] = [];
        for (let c = 0; c < cols; c++) {
          const u = c / (cols - 1) - 0.5;

          const waveArg = u * 4.9 - v * 2.35 - phase;
          const wave = Math.sin(waveArg) * 0.5 + 0.5;
          const elevation =
            Math.sin(waveArg) * 0.13 +
            Math.cos(u * 2.8 + v * 2.2 + phase) * 0.042;

          // Pronounced perspective tilt for cinematic depth.
          const depth = 1 + v * 0.44;
          const x = cx + u * spanX * depth - v * width * 0.15;
          const y = cy + v * spanY * (0.76 + v * 0.16) - elevation * height;

          const dist = Math.hypot(u * 1.92, v * 1.98);
          const fade = Math.max(0, 1 - dist ** 1.85) ** 1.4;
          const focus = Math.max(0, wave - 0.42) / 0.58;

          rowPts.push({ x, y, alpha: fade, wave, focus });
        }
        pts.push(rowPts);
      }

      ctx.save();

      // 2. Primary lattice basis edges + faint diagonal cross-vectors along the crest.
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const p = pts[r][c];
          if (p.alpha < 0.02) continue;

          if (c + 1 < cols) {
            const q = pts[r][c + 1];
            const a = Math.min(p.alpha, q.alpha);
            if (a > 0.02) {
              const mix = (p.wave + q.wave) * 0.5;
              const cr = Math.round(218 + (117 - 218) * mix);
              const cg = Math.round(186 + (228 - 186) * mix);
              const cb = Math.round(128 + (192 - 128) * mix);
              ctx.lineWidth = 0.72 + mix * 0.4;
              ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${(a * (0.12 + mix * 0.3) * entrance).toFixed(3)})`;
              ctx.beginPath();
              ctx.moveTo(p.x, p.y);
              ctx.lineTo(q.x, q.y);
              ctx.stroke();
            }
          }

          if (r + 1 < rows) {
            const q = pts[r + 1][c];
            const a = Math.min(p.alpha, q.alpha);
            if (a > 0.02) {
              const mix = (p.wave + q.wave) * 0.5;
              const cr = Math.round(218 + (117 - 218) * mix);
              const cg = Math.round(186 + (228 - 186) * mix);
              const cb = Math.round(128 + (192 - 128) * mix);
              ctx.lineWidth = 0.65 + mix * 0.28;
              ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${(a * (0.09 + mix * 0.21) * entrance).toFixed(3)})`;
              ctx.beginPath();
              ctx.moveTo(p.x, p.y);
              ctx.lineTo(q.x, q.y);
              ctx.stroke();
            }
          }

          // Diagonal lattice edge revealed only as the quantum crest passes.
          if (c + 1 < cols && r + 1 < rows && p.focus > 0.38) {
            const d = pts[r + 1][c + 1];
            const a = Math.min(p.alpha, d.alpha) * (p.focus - 0.38) * 0.5;
            if (a > 0.02) {
              ctx.lineWidth = 0.65;
              ctx.strokeStyle = `rgba(117, 228, 192, ${(a * entrance).toFixed(3)})`;
              ctx.beginPath();
              ctx.moveTo(p.x, p.y);
              ctx.lineTo(d.x, d.y);
              ctx.stroke();
            }
          }
        }
      }

      // 3. Highlighted key-exchange path sweeping smoothly along the central lattice row.
      const pathRow = Math.floor(rows * 0.48);
      ctx.beginPath();
      for (let c = 0; c < cols; c++) {
        const p = pts[pathRow][c];
        if (c === 0) ctx.moveTo(p.x, p.y);
        else ctx.lineTo(p.x, p.y);
      }
      ctx.lineWidth = 1.25;
      ctx.strokeStyle = `rgba(255, 240, 204, ${(0.26 * entrance).toFixed(3)})`;
      ctx.stroke();

      // Travelling luminous signal pulse along the central basis path.
      const travel = ((phase / TAU) % 1 + 1) % 1;
      const fIdx = 2 + travel * (cols - 5);
      const i0 = Math.min(cols - 2, Math.floor(fIdx));
      const frac = fIdx - i0;
      const p0 = pts[pathRow][i0];
      const p1 = pts[pathRow][i0 + 1];
      const sx = p0.x + (p1.x - p0.x) * frac;
      const sy = p0.y + (p1.y - p0.y) * frac;
      const sa = Math.min(p0.alpha, p1.alpha);

      if (sa > 0.05) {
        const sparkGlow = ctx.createRadialGradient(sx, sy, 0, sx, sy, 26);
        sparkGlow.addColorStop(0, `rgba(255, 247, 224, ${(0.62 * sa * entrance).toFixed(3)})`);
        sparkGlow.addColorStop(0.38, `rgba(117, 228, 192, ${(0.26 * sa * entrance).toFixed(3)})`);
        sparkGlow.addColorStop(1, "rgba(117, 228, 192, 0)");
        ctx.fillStyle = sparkGlow;
        ctx.beginPath();
        ctx.arc(sx, sy, 26, 0, TAU);
        ctx.fill();

        ctx.fillStyle = `rgba(255, 250, 232, ${(0.88 * sa * entrance).toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(sx, sy, 2.4, 0, TAU);
        ctx.fill();
      }

      // 4. Crisp lattice vertices with luminous halos along crest peaks.
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const p = pts[r][c];
          if (p.alpha < 0.03) continue;

          const cr = Math.round(224 + (117 - 224) * p.wave);
          const cg = Math.round(192 + (236 - 192) * p.wave);
          const cb = Math.round(134 + (198 - 134) * p.wave);
          const radius = 1.3 + p.focus * 1.75;
          const dotAlpha = p.alpha * (0.34 + p.focus * 0.5) * entrance;

          if (p.focus > 0.22) {
            ctx.beginPath();
            ctx.arc(p.x, p.y, radius * 3.1, 0, TAU);
            ctx.fillStyle = `rgba(${cr}, ${cg}, ${cb}, ${(dotAlpha * 0.16).toFixed(3)})`;
            ctx.fill();
          }

          ctx.beginPath();
          ctx.arc(p.x, p.y, radius, 0, TAU);
          ctx.fillStyle = `rgba(${cr}, ${cg}, ${cb}, ${dotAlpha.toFixed(3)})`;
          ctx.fill();
        }
      }

      // 5. Concentric orbital key-exchange rings anchored at the central focal node.
      const anchor = pts[pathRow][Math.floor(cols * 0.52)];
      if (anchor && anchor.alpha > 0.1) {
        const pulseA = 1 + 0.18 * Math.sin(phase * 2);
        const pulseB = 1 + 0.12 * Math.cos(phase * 2);
        ctx.beginPath();
        ctx.arc(anchor.x, anchor.y, 16 * pulseA, 0, TAU);
        ctx.strokeStyle = `rgba(246, 214, 159, ${(0.36 * anchor.alpha * entrance).toFixed(3)})`;
        ctx.lineWidth = 0.95;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(anchor.x, anchor.y, 32 * pulseB, 0, TAU);
        ctx.strokeStyle = `rgba(117, 228, 192, ${(0.2 * anchor.alpha * entrance).toFixed(3)})`;
        ctx.lineWidth = 0.8;
        ctx.stroke();
      }

      ctx.restore();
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

      waveTween = gsap.to(state, {
        phase: state.phase + TAU,
        duration: 22,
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

    media.add("(prefers-reduced-motion: reduce)", () => {
      state.entrance = 1;
      state.phase = 0.4;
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
