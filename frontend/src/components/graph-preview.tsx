"use client";

import { useMemo } from "react";
import { Background, Controls, MarkerType, ReactFlow, type Edge, type Node } from "@xyflow/react";
import type { Graph } from "@/lib/api";
import "@xyflow/react/dist/style.css";

const NODE_LIMIT = 48;
const EDGE_LIMIT = 100;
const resolutionColor = { confirmed: "#63efc5", inferred: "#8aa9a2", unresolved: "#f3bf7a" };

function layout(graph: Graph) {
  const ids = new Set<string>();
  for (const edge of graph.edges) {
    const missing = Number(!ids.has(edge.source)) + Number(!ids.has(edge.target) && edge.target !== edge.source);
    if (ids.size + missing <= NODE_LIMIT) {
      ids.add(edge.source);
      ids.add(edge.target);
    }
    if (ids.size >= NODE_LIMIT) break;
  }
  for (const node of graph.nodes) {
    if (ids.size >= NODE_LIMIT) break;
    ids.add(node.id);
  }
  const selected = graph.nodes.filter((node) => ids.has(node.id)).sort((a, b) =>
    a.type.localeCompare(b.type) || a.data.label.localeCompare(b.data.label));
  const columns = Math.min(6, Math.ceil(Math.sqrt(selected.length)));
  const nodes: Node[] = selected.map((node, index) => ({
    id: node.id,
    position: { x: (index % columns) * 230, y: Math.floor(index / columns) * 84 },
    data: { label: node.data.label },
    draggable: false,
    focusable: false,
  }));
  const edges: Edge[] = graph.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target))
    .slice(0, EDGE_LIMIT).map((edge) => ({
      id: edge.id, source: edge.source, target: edge.target,
      style: {
        stroke: resolutionColor[edge.data.resolution],
        strokeDasharray: edge.data.resolution === "confirmed" ? undefined : "4 3",
      },
      markerEnd: { type: MarkerType.ArrowClosed, color: resolutionColor[edge.data.resolution] },
      focusable: false,
    }));
  return { nodes, edges };
}

export function GraphPreview({ graph }: { graph: Graph }) {
  const { nodes, edges } = useMemo(() => layout(graph), [graph]);
  return (
    <figure className="graph-preview">
      <div className="graph-canvas" role="region" aria-label="Dependency graph preview">
        <ReactFlow
          colorMode="dark" nodes={nodes} edges={edges} fitView
          fitViewOptions={{ padding: 0.16 }} minZoom={0.12}
          nodesConnectable={false} nodesDraggable={false} elementsSelectable={false}
          nodesFocusable={false} edgesFocusable={false} zoomOnScroll={false}
        >
          <Background color="#31433d" gap={22} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <figcaption>Preview shows {nodes.length} of {graph.nodes.length} nodes and {edges.length} of {graph.edges.length} relationships. The table below lists every relationship.</figcaption>
    </figure>
  );
}
