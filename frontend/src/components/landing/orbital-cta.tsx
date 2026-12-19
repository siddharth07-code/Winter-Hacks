"use client";

import { useEffect, useId, useRef } from "react";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import gsap from "gsap";
import styles from "./landing.module.css";

const startingDistance = 111;

function createRim(radius: number) {
  const track = { x: 1, y: 1, width: 194, height: 48, rx: radius };
  const horizontal = track.width - 2 * radius;
  const vertical = track.height - 2 * radius;
  const quarter = Math.PI * radius / 2;
  const perimeter = 2 * (horizontal + vertical) + 4 * quarter;
  const left = track.x + radius;
  const right = track.x + track.width - radius;
  const top = track.y + radius;
  const bottom = track.y + track.height - radius;
  const sides = [
    { x: left, y: top, nx: 0, ny: -1, length: horizontal },
    { x: right, y: top, nx: 1, ny: 0, length: vertical },
    { x: right, y: bottom, nx: 0, ny: 1, length: horizontal },
    { x: left, y: bottom, nx: -1, ny: 0, length: vertical },
  ];

  function rimPoint(distance: number) {
    const remainder = distance % perimeter;
    let position = remainder < 0 ? remainder + perimeter : remainder;
    for (const [index, side] of sides.entries()) {
      const { x, y, nx, ny, length } = side;
      if (position < length) {
        return { x: x + nx * radius - ny * position, y: y + ny * radius + nx * position, nx, ny };
      }
      position -= length;
      if (position < quarter || index === sides.length - 1) {
        const angle = (index - 1) * Math.PI / 2 + position / radius;
        const end = sides[(index + 1) % sides.length];
        const ox = Math.cos(angle);
        const oy = Math.sin(angle);
        return { x: end.x + radius * ox, y: end.y + radius * oy, nx: ox, ny: oy };
      }
      position -= quarter;
    }
    throw new Error("The perimeter point is outside its track");
  }

  function trailShape(distance: number) {
    const tail = rimPoint(distance - 67);
    const head = rimPoint(distance);
    const outer: string[] = [];
    const inner: string[] = [];
    const xy = (x: number, y: number) => `${x.toFixed(2)} ${y.toFixed(2)}`;
    const headWidth = 1.09;
    for (let i = 0; i <= 22; i++) {
      const travel = i / 22;
      const { x, y, nx, ny } = rimPoint(distance - 67 * (1 - travel));
      const width = headWidth * travel ** .73;
      outer.push(xy(x + nx * width, y + ny * width));
      inner.unshift(xy(x - nx * width, y - ny * width));
    }
    const leading = xy(head.x - head.ny * headWidth * 1.45, head.y + head.nx * headWidth * 1.45);
    return { d: `M${outer.join("L")}Q${leading} ${inner.join("L")}Z`, tail, head };
  }

  return { track, perimeter, trailShape, restingTrail: trailShape(startingDistance) };
}

const classicRim = createRim(24);
const satinRim = createRim(12);

export function OrbitalCta({ href, label, satin = false }: { href: string; label: string; satin?: boolean }) {
  const { track, perimeter, trailShape, restingTrail } = satin ? satinRim : classicRim;
  const trailId = useId();
  const anchor = useRef<HTMLAnchorElement>(null);
  const trail = useRef<SVGPathElement>(null);
  const gradient = useRef<SVGLinearGradientElement>(null);

  useEffect(() => {
    const link = anchor.current;
    const ribbon = trail.current;
    const stroke = gradient.current;
    if (!link || !ribbon || !stroke) return;
    const media = gsap.matchMedia();

    media.add("(prefers-reduced-motion: no-preference)", () => {
      const position = { distance: startingDistance };
      const paint = ({ d, tail, head }: ReturnType<typeof trailShape>) => {
        ribbon.setAttribute("d", d);
        stroke.setAttribute("x1", String(tail.x));
        stroke.setAttribute("y1", String(tail.y));
        stroke.setAttribute("x2", String(head.x));
        stroke.setAttribute("y2", String(head.y));
      };
      const orbit = gsap.to(position, {
        distance: startingDistance + perimeter,
        duration: 5.6,
        ease: "none",
        repeat: -1,
        paused: true,
        onUpdate: () => paint(trailShape(position.distance)),
      });
      const slide = link.closest<HTMLElement>("[data-slide]");
      const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");
      const unit = gsap.utils.clamp(0, 1);
      const light = { x: 31, y: -29 };
      const reflect = satin ? null : {
        x: gsap.quickTo(light, "x", {
          duration: .37, ease: "power2.out", onUpdate: () => link.style.setProperty("--metal-light-x", `${light.x}%`),
        }),
        y: gsap.quickTo(light, "y", {
          duration: .37, ease: "power2.out", onUpdate: () => link.style.setProperty("--metal-light-y", `${light.y}%`),
        }),
      };
      let visible = false;

      const pace = (timeScale: number) => {
        gsap.to(orbit, { timeScale, duration: .45, ease: "power2.out", overwrite: true });
      };
      const sync = () => {
        const active = visible && !document.hidden && !slide?.inert;
        if (!active) pace(1);
        orbit.paused(!active);
      };
      const orbitVisibility = new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting;
        sync();
      });
      const slideState = new MutationObserver(sync);
      const enter = (event: PointerEvent) => {
        if (event.pointerType !== "touch" && finePointer.matches) pace(1.34);
      };
      const move = (event: PointerEvent) => {
        if (!reflect || event.pointerType === "touch" || !finePointer.matches) return;
        const bounds = link.getBoundingClientRect();
        reflect.x(8 + unit((event.clientX - bounds.left) / bounds.width) * 84);
        reflect.y(-45 + unit((event.clientY - bounds.top) / bounds.height) * 92);
      };
      const leave = () => {
        pace(1);
        reflect?.x(31);
        reflect?.y(-29);
      };

      orbitVisibility.observe(link);
      if (slide) slideState.observe(slide, { attributes: true, attributeFilter: ["inert"] });
      document.addEventListener("visibilitychange", sync);
      link.addEventListener("pointerenter", enter);
      if (reflect) link.addEventListener("pointermove", move);
      link.addEventListener("pointerleave", leave);
      link.addEventListener("pointercancel", leave);
      return () => {
        orbitVisibility.disconnect();
        slideState.disconnect();
        document.removeEventListener("visibilitychange", sync);
        link.removeEventListener("pointerenter", enter);
        link.removeEventListener("pointermove", move);
        link.removeEventListener("pointerleave", leave);
        link.removeEventListener("pointercancel", leave);
        gsap.killTweensOf(orbit);
        paint(restingTrail);
        link.style.removeProperty("--metal-light-x");
        link.style.removeProperty("--metal-light-y");
      };
    });

    return () => { media.revert(); };
  }, [perimeter, restingTrail, satin, trailShape]);

  return (
    <Link ref={anchor} href={href} className={satin ? `${styles.orbitalLink} ${styles.satinLink}` : styles.orbitalLink}>
      <span className={styles.orbitalCapsule}>
        <svg className={styles.orbitalTrack} viewBox="0 0 196 50" preserveAspectRatio="none" fill="none" aria-hidden="true" focusable="false">
          <defs>
            <linearGradient id={trailId} gradientUnits="userSpaceOnUse" ref={gradient}
              x1={restingTrail.tail.x} y1={restingTrail.tail.y} x2={restingTrail.head.x} y2={restingTrail.head.y}>
              <stop offset="0" stopColor="#e3ae60" stopOpacity="0" />
              <stop offset=".24" stopColor="#e3ae60" stopOpacity=".18" />
              <stop offset=".54" stopColor="#f2ca85" stopOpacity=".59" />
              <stop offset=".83" stopColor="#ffe1a0" stopOpacity=".94" />
              <stop offset="1" stopColor="#fff7d8" />
            </linearGradient>
          </defs>
          <rect {...track} className={styles.orbitalOutline} />
          <path ref={trail} data-orbital-trail="" d={restingTrail.d} fill={`url(#${trailId})`} />
        </svg>
        <span className={styles.orbitalInscription}>{label}</span>
        <ArrowUpRight size={satin ? 16 : 17} strokeWidth={1.55} className={styles.orbitalArrow} aria-hidden="true" />
      </span>
    </Link>
  );
}
