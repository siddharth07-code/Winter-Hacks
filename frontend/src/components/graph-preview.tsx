"use client";

import { useEffect, useMemo, useRef } from "react";
import gsap from "gsap";
import { Background, BaseEdge, Controls, Handle, MarkerType, Position, ReactFlow, getViewportForBounds, useReactFlow,
  type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";
import { Blocks, Box, FileCode2, Fingerprint, FolderClosed, KeyRound, Network, ShieldAlert } from "lucide-react";
import type { AtlasItem, Route } from "./observatory/atlas-model";
import "@xyflow/react/dist/style.css";

const width = 211;
const height = 54;

type AtlasNode = Node<{ item: AtlasItem; risk?: string; heading?: boolean }, "atlas">;
type AtlasEdge = Edge<{ count: number; offset: number; wrap: boolean }, "atlas">;
const symbols = { cluster: FolderClosed, internal_module: Blocks, source_file: FileCode2, external_library: Box,
  unresolved_dependency: Network, operation: Fingerprint, algorithm: KeyRound, protocol: Network, certificate: KeyRound, risk_assessment: ShieldAlert };

function MapNode({ data, selected }: NodeProps<AtlasNode>) {
  if (data.heading) return <span className="atlas-lane">{data.item.label}</span>;
  const Icon = symbols[data.item.kind];
  return <div className="atlas-node" data-kind={data.item.kind} data-risk={data.risk} data-selected={selected}>
    <Handle type="target" id="in" position={Position.Left} />
    <Handle type="target" id="return" position={Position.Right} />
    <Handle type="source" id="out" position={Position.Right} />
    <Handle type="source" id="back" position={Position.Left} />
    <span className="atlas-node-icon"><Icon size={16} strokeWidth={1.6} aria-hidden="true" /></span>
    <span className="atlas-node-text"><strong title={data.item.label}>{data.item.label}</strong><small>{data.item.detail}</small></span>
    {data.risk && <span className="atlas-risk" title={`${data.risk} migration urgency`} />}
  </div>;
}

function MapEdge({ id, sourceX, sourceY, targetX, targetY, markerEnd, style, data }: EdgeProps<AtlasEdge>) {
  const offset = data?.offset ?? 0;
  const endSign = targetX >= sourceX ? 1 : -1;
  const gap = Math.max(40, Math.abs(targetX - sourceX) * .5);
  const a = data?.wrap ? sourceX + 53 + Math.abs(offset) : sourceX + endSign * gap;
  const b = data?.wrap ? targetX + 53 + Math.abs(offset) : targetX - endSign * gap;
  const loop = data?.wrap && sourceX === targetX && sourceY === targetY;
  const path = `M${sourceX},${sourceY} C${a},${sourceY + offset - (loop ? 38 : 0)} ${b},${targetY + offset + (loop ? 38 : 0)} ${targetX},${targetY}`;
  const x = (sourceX + targetX + 3 * a + 3 * b) / 8;
  const y = (sourceY + targetY) / 2 + offset * .75;
  return <>
    <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} interactionWidth={18} />
    {data && data.count > 1 && <text className="atlas-route-count" aria-hidden="true" x={x} y={y - 5} textAnchor="middle">{data.count}</text>}
  </>;
}

const nodeTypes = { atlas: MapNode };
const edgeTypes = { atlas: MapEdge };

function Camera({ nodes, cameraKey, reset }: { nodes: AtlasNode[]; cameraKey: string; reset: number }) {
  const { getViewport, setViewport } = useReactFlow<AtlasNode, AtlasEdge>();
  const host = useRef<HTMLSpanElement>(null);
  const animation = useRef<gsap.core.Tween | undefined>(undefined);
  const extents = useMemo(() => ({
    x: 0, y: -40, width: Math.max(width, ...nodes.map((node) => node.position.x + width + 36)),
    height: 46 + Math.max(height, ...nodes.filter((node) => !node.data.heading).map((node) => node.position.y + height)),
  }), [nodes]);
  const bounds = useRef(extents);
  useEffect(() => { bounds.current = extents; }, [extents]);

  useEffect(() => {
    const surface = host.current?.closest<HTMLElement>(".react-flow");
    if (!surface) return;
    const preference = matchMedia("(prefers-reduced-motion: reduce)");
    function frame() {
      if (!surface?.clientWidth || !surface.clientHeight) return;
      animation.current?.kill();
      const end = getViewportForBounds(bounds.current, surface.clientWidth, surface.clientHeight, .18, 1.16, .12);
      if (preference.matches) { void setViewport(end); return; }
      const viewport = getViewport();
      animation.current = gsap.to(viewport, {
        ...end, duration: .38, ease: "power3.out",
        onUpdate: () => { void setViewport(viewport); },
      });
    }
    const observer = new ResizeObserver(frame);
    observer.observe(surface);
    let gestureFrame = 0;
    const interrupt = () => animation.current?.kill();
    const fitOnPreference = () => frame();
    preference.addEventListener("change", fitOnPreference);
    surface.addEventListener("pointerdown", interrupt);
    surface.addEventListener("wheel", interrupt, { passive: true });
    gestureFrame = requestAnimationFrame(frame);
    return () => {
      observer.disconnect();
      vanish();
    };
    function vanish() {
      preference.removeEventListener("change", fitOnPreference);
      surface?.removeEventListener("pointerdown", interrupt);
      surface?.removeEventListener("wheel", interrupt);
      cancelAnimationFrame(gestureFrame);
      animation.current?.kill();
    }
  }, [cameraKey, reset, getViewport, setViewport]);

  return <span ref={host} hidden />;
}

export function GraphPlane({ items, routes, lanes, selection, selectedRoute, risks, onSelect, onRoute, reset, cameraKey }: {
  items: AtlasItem[]; routes: Route[]; lanes: string[]; selection: string; selectedRoute: string;
  risks: Map<string, string>; onSelect: (id: string) => void; onRoute: (id: string) => void; reset: number; cameraKey: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const { nodes, edges } = useMemo(() => {
    const totals = lanes.map((_, lane) => items.filter((item) => item.lane === lane).length);
    let activeColumn = 0;
    const columns = totals.map((count) => count ? activeColumn++ : -1);
    const max = Math.max(1, ...totals);
    const rows = lanes.map(() => 0);
    const byId = new Map(items.map((item) => [item.id, item]));
    const nodes: AtlasNode[] = lanes.flatMap((label, lane) => totals[lane] ? [{
      id: `atlas-head-${lane}`, type: "atlas", position: { x: columns[lane] * 318, y: -38 },
      data: { item: { id: label, label, detail: "", kind: "cluster", lane }, heading: true },
      focusable: false, selectable: false, draggable: false, width, height: 24,
      ariaRole: "presentation",
    }] : []);
    for (const item of items) {
      nodes.push({
        id: item.id, type: "atlas", width, height, selected: item.id === selection,
        position: { x: columns[item.lane] * 318, y: ((max - totals[item.lane]) / 2 + rows[item.lane]++) * 72 },
        data: { item, risk: risks.get(item.id) },
        ariaLabel: `${item.label}, ${item.detail}${risks.has(item.id) ? `, ${risks.get(item.id)} migration urgency` : ""}`,
        ariaRole: "button", draggable: false,
      });
    }
    const pairs = new Set(routes.map(({ source, target }) => JSON.stringify([source, target])));
    const edges: AtlasEdge[] = routes.map((route) => {
      const a = byId.get(route.source)?.lane ?? 0;
      const b = byId.get(route.target)?.lane ?? 0;
      const highlight = route.id === selectedRoute || route.source === selection || route.target === selection;
      const pinned = selectedRoute || selection;
      const neutral = route.edges.some((edge) => edge.data.resolution !== "confirmed");
      const stroke = highlight ? "#d5ba87" : "#8f9cad";
      const reverse = pairs.has(JSON.stringify([route.target, route.source]));
      return {
        id: route.id, type: "atlas", source: route.source, target: route.target,
        sourceHandle: a <= b ? "out" : "back", targetHandle: a < b ? "in" : "return",
        ariaLabel: `${byId.get(route.source)?.label} to ${byId.get(route.target)?.label}, ${route.edges.length} source relationships`,
        data: { count: route.edges.length, offset: reverse ? (route.source < route.target ? -23 : 23) : 0, wrap: a === b },
        style: { stroke, opacity: pinned && !highlight ? .32 : highlight ? 1 : .72,
          strokeWidth: highlight ? 1.8 : Math.min(2.3, 1.05 + Math.log10(route.edges.length) * .55),
          strokeDasharray: neutral ? "5 4" : undefined },
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: stroke },
      };
    });
    return { nodes, edges };
  }, [items, lanes, risks, routes, selectedRoute, selection]);

  useEffect(() => {
    const canvas = host.current;
    if (!canvas || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const animation = gsap.timeline();
    animation.fromTo(canvas.querySelectorAll(".atlas-node"), { opacity: .32, y: 9, scale: .96 },
      { opacity: 1, y: 0, scale: 1, duration: .28, stagger: .014, ease: "power2.out", clearProps: "opacity,transform" }, 0)
      .fromTo(canvas.querySelectorAll(".react-flow__edges"), { opacity: .15 },
        { opacity: 1, duration: .31, ease: "power2.out", clearProps: "opacity" }, .055);
    return () => { animation.progress(1).kill(); };
  }, [cameraKey]);

  return <div className="atlas-flow" ref={host} onKeyDownCapture={(event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const target = (event.target as HTMLElement).closest("[data-id]");
    const id = target?.getAttribute("data-id");
    if (!id || !target) return;
    if (target.classList.contains("react-flow__node") && items.some((item) => item.id === id)) onSelect(id);
    else if (target.classList.contains("react-flow__edge")) onRoute(id);
    else return;
    event.preventDefault();
    event.stopPropagation();
  }}>
    <ReactFlow<AtlasNode, AtlasEdge> colorMode="dark" nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
      minZoom={.18} maxZoom={2.7}
      nodesConnectable={false} nodesDraggable={false} zoomOnScroll={false} zoomOnDoubleClick={false}
      onNodeClick={(_, node) => { if (!node.data.heading) onSelect(node.id); }}
      onEdgeClick={(_, edge) => onRoute(edge.id)}
      proOptions={{ hideAttribution: false }}>
      <Background color="#333945" gap={25} size={.9} />
      <Controls showInteractive={false} showFitView={false} />
      <Camera nodes={nodes} cameraKey={cameraKey} reset={reset} />
    </ReactFlow>
  </div>;
}
