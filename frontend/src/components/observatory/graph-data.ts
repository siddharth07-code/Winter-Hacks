import type { Assessment, Graph } from "@/lib/api";

export type GraphNode = Graph["nodes"][number];
export type GraphEdge = Graph["edges"][number];
export type NodeKind = GraphNode["type"];
export type GraphTopology = Pick<Graph, "nodes" | "edges">;
export type AssessmentLink = { node: GraphNode; edge: GraphEdge };
type FindingAssessment = Assessment["assessments"][number];
export type AssessmentContext = AssessmentLink & { assessment?: FindingAssessment };

const usageRole: Partial<Record<GraphEdge["type"], FindingAssessment["role"]>> = {
  uses_algorithm: "source", configures_protocol: "source",
  subject_key_algorithm: "certificate_subject_key", certificate_signature_algorithm: "certificate_signature",
};

export const kindLabels: Record<NodeKind, string> = {
  source_file: "Source file", internal_module: "Module", external_library: "Library",
  unresolved_dependency: "Unresolved dependency", algorithm: "Algorithm", protocol: "Protocol",
  operation: "Operation", certificate: "Certificate", risk_assessment: "Risk assessment",
};

export function projectGraph(graph: GraphTopology) {
  const nodes = graph.nodes.filter((node) => node.type !== "risk_assessment");
  const visible = new Set(nodes.map((node) => node.id));
  const edges = graph.edges.filter((edge) => edge.type !== "assessed_by" && visible.has(edge.source) && visible.has(edge.target));
  const rawNodes = new Map(graph.nodes.map((node) => [node.id, node]));
  const contexts = new Map<string, Map<string, AssessmentLink>>();
  const byOccurrence = new Map<string, AssessmentLink>();
  const occurrenceKey = (owner: string, finding: string, role: string) => JSON.stringify([owner, finding, role]);
  function attach(owner: string, link: AssessmentLink) {
    const links = contexts.get(owner) ?? new Map<string, AssessmentLink>();
    links.set(link.edge.id, link);
    contexts.set(owner, links);
  }
  for (const edge of graph.edges) {
    if (edge.type !== "assessed_by" || !visible.has(edge.source)) continue;
    const node = rawNodes.get(edge.target);
    if (node?.type !== "risk_assessment") continue;
    const link = { node, edge };
    attach(edge.source, link);
    const { finding_id, assessment_role } = node.data;
    if (finding_id && assessment_role) byOccurrence.set(occurrenceKey(edge.source, finding_id, assessment_role), link);
  }
  for (const edge of edges) {
    const role = usageRole[edge.type];
    const finding = edge.data.evidence.finding_id;
    if (!role || !finding) continue;
    const link = byOccurrence.get(occurrenceKey(edge.source, finding, role));
    if (link) attach(edge.target, link);
  }
  return { nodes, edges, contexts };
}

export function indexGraph(graph: GraphTopology, impacts: Graph["impacts"]) {
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]));
  const adjacent = new Map<string, GraphEdge[]>();
  for (const edge of graph.edges) {
    for (const id of edge.source === edge.target ? [edge.source] : [edge.source, edge.target]) {
      const edges = adjacent.get(id);
      if (edges) edges.push(edge);
      else adjacent.set(id, [edge]);
    }
  }
  const filesByPath = new Map(graph.nodes.flatMap((node) =>
    node.type === "source_file" && node.data.path ? [[node.data.path, node.id] as const] : []));
  return { nodes, adjacent, filesByPath, impacts: new Map(impacts.map((impact) => [impact.subject, impact])) };
}

function traverse(roots: string[], neighbors: (id: string) => string[]) {
  const seen = new Set(roots);
  const queue = [...seen];
  const start = queue.length;
  for (let cursor = 0; cursor < queue.length; cursor++) {
    for (const id of neighbors(queue[cursor])) {
      if (seen.has(id)) continue;
      seen.add(id);
      queue.push(id);
    }
  }
  return queue.slice(start);
}

export function structuralImpact(index: ReturnType<typeof indexGraph>, subject: GraphNode) {
  const existing = index.impacts.get(subject.id);
  if (existing) return existing;
  const incoming = (id: string, accept: (edge: GraphEdge) => boolean) =>
    (index.adjacent.get(id) ?? []).filter((edge) => edge.target === id && accept(edge)).map((edge) => edge.source);
  const isFile = (id: string) => index.nodes.get(id)?.type === "source_file";
  const isModule = (id: string) => index.nodes.get(id)?.type === "internal_module";
  const library = subject.type === "external_library" || subject.type === "unresolved_dependency";
  const files = subject.type === "internal_module" || library
    ? [...new Set((index.adjacent.get(subject.id) ?? []).flatMap((edge) => {
      if (subject.type === "internal_module" && edge.type === "defined_in" && edge.source === subject.id) return [edge.target];
      const file = library && edge.type === "imports" && edge.target === subject.id && index.filesByPath.get(edge.data.evidence.path);
      return file ? [file] : [];
    }))]
    : [subject.id, ...traverse([subject.id], (id) => incoming(id,
      (edge) => Boolean(usageRole[edge.type]) || edge.type === "contains_operation" || edge.type === "contains_certificate"))].filter(isFile);
  const seeds = subject.type === "internal_module" ? [subject.id]
    : library ? [] : files.flatMap((id) => incoming(id, (edge) => edge.type === "defined_in")).filter(isModule);
  const roots = library ? [subject.id] : seeds;
  const dependents = (confirmed: boolean) => traverse(roots, (id) => incoming(id, (edge) =>
    edge.type === "imports" && (confirmed ? edge.data.resolution === "confirmed" : edge.data.resolution !== "unresolved")
  )).filter(isModule);
  return {
    evidence_files: files.sort(),
    seed_modules: [...new Set(seeds)].sort(),
    structural_blast_radius: [...new Set([...seeds, ...dependents(false)])].sort(),
    confirmed_structural_dependents: dependents(true).sort(),
    runtime_impact: "unknown",
  };
}

export function assessmentContexts(projection: ReturnType<typeof projectGraph>, assessment?: Assessment) {
  const byId = new Map(assessment?.assessments.map((item) => [`${item.evidence.finding_id}/${item.role}`, item]));
  return new Map([...projection.contexts].map(([id, links]) => [id, [...links.values()].map((link) => ({
    ...link, assessment: byId.get(link.node.data.assessment_id ?? ""),
  }))]));
}

export function nodeRisk(contexts?: AssessmentContext[]) {
  const level = contexts?.some(({ assessment }) => assessment?.priority.level === "immediate") ? "immediate"
    : contexts?.some(({ assessment }) => assessment?.priority.level === "high") ? "high" : null;
  return level;
}

export function explorationOrder(graph: GraphTopology, index: ReturnType<typeof indexGraph>) {
  const anchors = graph.nodes.filter((node) => node.type === "algorithm" || node.type === "protocol" || node.type === "certificate");
  const queue: GraphNode[] = [];
  const seen = new Set<string>();
  function add(node: GraphNode | undefined) {
    if (!node || seen.has(node.id)) return;
    seen.add(node.id);
    queue.push(node);
  }
  for (const node of [...anchors, ...graph.nodes]) {
    const start = queue.length;
    add(node);
    for (let cursor = start; cursor < queue.length; cursor++) {
      const { id } = queue[cursor];
      for (const edge of index.adjacent.get(id) ?? []) {
        add(index.nodes.get(edge.source === id ? edge.target : edge.source));
      }
    }
  }
  return queue;
}

export function visibleNetwork(index: ReturnType<typeof indexGraph>, candidates: GraphNode[], selected: string,
  exact: GraphEdge | undefined, page: number, limit: number, allowed?: Set<string>) {
  const pages = Math.max(1, Math.ceil(candidates.length / limit));
  const currentPage = Math.min(page, pages - 1);
  const window = candidates.slice(currentPage * limit, (currentPage + 1) * limit);
  const ids = new Set<string>();
  for (const id of [selected, exact?.source, exact?.target]) if (id) ids.add(id);
  if (selected && !allowed) {
    const eligible = new Set(candidates.map((node) => node.id));
    for (const edge of index.adjacent.get(selected) ?? []) {
      const neighbor = edge.source === selected ? edge.target : edge.source;
      if (eligible.has(neighbor)) ids.add(neighbor);
      if (ids.size >= 96) break;
    }
  }
  for (const node of window) {
    if (ids.size >= limit) break;
    ids.add(node.id);
  }
  const edgeLimit = limit === 160 ? 520 : 1250;
  const edges = new Map<string, GraphEdge>();
  for (const id of [selected, ...ids]) {
    for (const edge of index.adjacent.get(id) ?? []) {
      if (edges.size >= edgeLimit) break;
      if ((!allowed || allowed.has(edge.id)) && ids.has(edge.source) && ids.has(edge.target)) edges.set(edge.id, edge);
    }
    if (edges.size >= edgeLimit) break;
  }
  if (exact && (!allowed || allowed.has(exact.id))) edges.set(exact.id, exact);
  return { nodes: [...ids].flatMap((id) => index.nodes.get(id) ?? []), edges: [...edges.values()], pages, currentPage };
}

const tones: Partial<Record<NodeKind, string>> = {
  source_file: "#b1c5de", internal_module: "#96b7e0", algorithm: "#e2cca7", protocol: "#a6cecf",
  operation: "#b4bce5",
};

export function byNodeKindColor(kind: NodeKind) {
  return tones[kind] ?? "#adc1d9";
}
