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

    const state = { phase: .8, entrance: 1 };
    let width = 0;
    let height = 0;
    let currentDpr = 0;
    let visible = true;
    let satin: CanvasGradient;

    const draw = () => {
      if (!width || !height) return;
      ctx.clearRect(0, 0, width, height);
      const { phase, entrance } = state;
      const span = Math.min(height, width * .87);
      const lift = .035 * Math.sin(phase);
      const waist = .565 + .036 * Math.cos(phase);
      const crest = .45 + lift;
      const hem = .61 + .018 * Math.sin(phase - .7);
      const slope = .22 + .026 * Math.sin(phase + .7);

      ctx.save();
      ctx.translate(0, (height - span) * .5);
      ctx.scale(width, span);

      // One continuous silhouette keeps the narrow fold free of subpixel stripes.
      ctx.beginPath();
      ctx.moveTo(0, .3);
      ctx.bezierCurveTo(.26, .62 - lift, waist - .18, crest + slope, waist, crest);
      ctx.bezierCurveTo(waist + .18, crest - slope, .82, .065 - lift, 1, .44);
      ctx.lineTo(1, .62);
      ctx.bezierCurveTo(.82, .4 + lift, waist + .18, hem - .17, waist, hem);
      ctx.bezierCurveTo(waist - .18, hem + .17, .26, .98 - lift, 0, .62);
      ctx.closePath();
      ctx.globalAlpha = entrance;
      ctx.fillStyle = satin;
      ctx.fill();

      // Light rolls across the fabric perpendicular to the tangent at the waist.
      const sheen = ctx.createLinearGradient(waist, crest, waist + slope, crest + .18);
      sheen.addColorStop(0, "#fff1ce00");
      sheen.addColorStop(.09, "#fff1ce85");
      sheen.addColorStop(.22, "#ffde9900");
      sheen.addColorStop(.35, "#241e1980");
      sheen.addColorStop(.55, "#0c110fd9");
      ctx.globalCompositeOperation = "source-atop";
      ctx.globalAlpha = 1;
      ctx.fillStyle = sheen;
      ctx.fillRect(0, 0, 1, 1);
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
      satin = ctx.createLinearGradient(0, 0, 1, 0);
      satin.addColorStop(.14, "#97795400");
      satin.addColorStop(.36, "#ad875133");
      satin.addColorStop(.51, "#d8af75a3");
      satin.addColorStop(.59, "#f6d69fd9");
      satin.addColorStop(.68, "#c39e6c8c");
      satin.addColorStop(.81, "#7caa943d");
      satin.addColorStop(.98, "#567c7000");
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

      let lastFrame = -1;
      waveTween = gsap.to(state, {
        phase: state.phase + TAU,
        duration: 24,
        ease: "none",
        repeat: -1,
        onUpdate() {
          const frame = Math.floor(this.totalTime() * 30);
          if (frame === lastFrame) return;
          lastFrame = frame;
          draw();
        },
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
      state.phase = .8;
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
