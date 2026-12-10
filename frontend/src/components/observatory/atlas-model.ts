import { kindLabels, type GraphEdge, type GraphNode, type GraphTopology } from "./graph-data";

export type Level = "repository" | "module" | "asset";
export type Cluster = { id: string; label: string; kind: "source" | "dependency"; members: GraphNode[]; files: number; modules: number; internal: number };
export type AtlasItem = { id: string; label: string; detail: string; kind: "cluster" | GraphNode["type"]; lane: number };
export type Route = { id: string; source: string; target: string; edges: GraphEdge[] };

function fileScope(path?: string | null) {
  return path?.includes("/") ? path.split("/")[0] : "";
}

export function repositoryAtlas(graph: GraphTopology) {
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]));
  const paths = new Map<string, string>();
  const owners = new Map<string, string>();
  for (const edge of graph.edges) {
    if (edge.type === "defined_in") {
      const path = nodes.get(edge.target)?.data.path;
      if (path && !paths.has(edge.source)) paths.set(edge.source, path);
    } else if (edge.type === "contains_operation" || edge.type === "contains_certificate") {
      if (!owners.has(edge.target)) owners.set(edge.target, edge.source);
    }
  }
  const clusters = new Map<string, Cluster>();
  const membership = new Map<string, string>();
  for (const node of graph.nodes) {
    let kind: Cluster["kind"] = "dependency";
    let key = "", label = "";
    switch (node.type) {
      case "source_file":
      case "internal_module":
      case "operation":
      case "certificate": {
        const owner = owners.get(node.id);
        const source = nodes.get(owner ?? "");
        const scope = fileScope(node.data.path ?? paths.get(node.id) ?? source?.data.path);
        kind = "source";
        key = `source:${scope}`;
        label = scope ? `${scope}/` : "Repository root";
        break;
      }
      case "external_library": key = "libraries"; label = "External libraries"; break;
      case "unresolved_dependency": key = "unresolved"; label = "Unresolved imports"; break;
      default: key = "crypto"; label = "Cryptographic assets";
    }
    const id = `cluster:${key}`;
    const cluster = clusters.get(id) ?? { id, label, kind, members: [], files: 0, modules: 0, internal: 0 };
    cluster.members.push(node);
    cluster.files += Number(node.type === "source_file");
    cluster.modules += Number(node.type === "internal_module");
    clusters.set(id, cluster);
    membership.set(node.id, id);
  }
  const routes = new Map<string, Route>();
  for (const edge of graph.edges) {
    const source = membership.get(edge.source), target = membership.get(edge.target);
    if (!source || !target) continue;
    if (source === target) { clusters.get(source)!.internal++; continue; }
    const id = JSON.stringify([source, target]);
    const route = routes.get(id) ?? { id, source, target, edges: [] };
    route.edges.push(edge);
    routes.set(id, route);
  }
  return {
    clusters, membership, routes: [...routes.values()],
    sources: [...clusters.values()].filter((group) => group.kind === "source").sort((a, b) =>
      b.modules - a.modules || b.files - a.files || a.label.localeCompare(b.label)),
    dependencies: [...clusters.values()].filter((group) => group.kind === "dependency").sort((a, b) => a.label.localeCompare(b.label)),
  };
}

export function item(node: GraphNode, lane: number): AtlasItem {
  return { id: node.id, label: node.data.label, detail: kindLabels[node.type], kind: node.type, lane };
}

export function clusterItem(cluster: Cluster): AtlasItem {
  const detail = cluster.kind === "source"
    ? `${cluster.modules} modules · ${cluster.files} files` : `${cluster.members.length} ${cluster.members.length === 1 ? "entry" : "entries"}`;
  const kind = cluster.kind === "source" ? "cluster" :
    cluster.id === "cluster:crypto" ? "algorithm" : cluster.id === "cluster:unresolved" ? "unresolved_dependency" : "external_library";
  return { id: cluster.id, label: cluster.label, detail, kind, lane: cluster.kind === "source" ? 0 : 1 };
}

export function parallelRoutes(edges: GraphEdge[], items: AtlasItem[]) {
  const ids = new Set(items.map((node) => node.id));
  const grouped = new Map<string, Route>();
  for (const edge of edges) {
    if (!ids.has(edge.source) || !ids.has(edge.target)) continue;
    const id = JSON.stringify([edge.source, edge.target]);
    const route = grouped.get(id) ?? { id, source: edge.source, target: edge.target, edges: [] };
    route.edges.push(edge);
    grouped.set(id, route);
  }
  return [...grouped.values()];
}

export function scopedMap(core: GraphNode[], selected: GraphNode | undefined, adjacent: Map<string, GraphEdge[]>,
  nodes: Map<string, GraphNode>, showFiles: boolean) {
  const placements = new Map(core.map((node) => [node.id, item(node, 0)]));
  const edges = scopedRelationships(core, adjacent, showFiles);
  const candidates = new Map<string, GraphNode>();
  for (const edge of edges) {
    for (const id of [edge.source, edge.target]) {
      const found = nodes.get(id);
      if (found && !placements.has(id)) candidates.set(id, found);
    }
  }
  const priority = new Set((adjacent.get(selected?.id ?? "") ?? []).flatMap((edge) => [edge.source, edge.target]));
  for (const node of [...candidates.values()].sort((a, b) => Number(priority.has(b.id)) - Number(priority.has(a.id))
    || a.data.label.localeCompare(b.data.label)).slice(0, 7)) {
    placements.set(node.id, item(node, 1));
  }
  const items = [...placements.values()];
  return { items, routes: parallelRoutes(edges, items) };
}

export function scopedRelationships(core: GraphNode[], adjacent: Map<string, GraphEdge[]>, showFiles: boolean) {
  const edges = new Map<string, GraphEdge>();
  for (const node of core) {
    for (const edge of adjacent.get(node.id) ?? []) {
      if (edge.type === "imports" || (edge.type === "defined_in" ? showFiles : node.type !== "internal_module")) {
        edges.set(edge.id, edge);
      }
    }
  }
  return [...edges.values()];
}

export function assetMap(asset: GraphNode, adjacent: Map<string, GraphEdge[]>, nodes: Map<string, GraphNode>,
  direction: "all" | "incoming" | "outgoing", isolated: boolean, page: number) {
  const roots = adjacent.get(asset.id) ?? [];
  const incoming = new Map<string, AtlasItem>(), outgoing = new Map<string, AtlasItem>();
  for (const edge of roots) {
    const upstream = edge.target === asset.id && edge.source !== asset.id;
    const node = nodes.get(upstream ? edge.source : edge.target);
    if (!node || node.id === asset.id || (upstream ? direction === "outgoing" : direction === "incoming")) continue;
    const target = upstream ? incoming : outgoing;
    target.set(node.id, item(node, upstream ? 0 : 2));
  }
  const pages = Math.max(1, Math.ceil(Math.max(incoming.size, outgoing.size) / 5));
  const offset = Math.min(page, pages - 1) * 5;
  const left = [...incoming.values()].slice(offset, offset + 5);
  const leftIds = new Set(left.map((node) => node.id));
  const right = [...outgoing.values()].slice(offset, offset + 5).filter((node) => !leftIds.has(node.id));
  const items = [...left, item(asset, 1), ...right];
  const edges = new Map<string, GraphEdge>();
  for (const node of items) {
    for (const edge of adjacent.get(node.id) ?? []) {
      const incident = edge.source === asset.id || edge.target === asset.id;
      if (incident ? (direction === "all" || (direction === "incoming" ? edge.target === asset.id : edge.source === asset.id))
        : !isolated && direction === "all") edges.set(edge.id, edge);
    }
  }
  return { items, routes: parallelRoutes([...edges.values()], items), pages };
}
