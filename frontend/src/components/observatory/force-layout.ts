import type { GraphEdge, GraphNode } from "./graph-data";

export type Body = { x: number; y: number; z: number; vx: number; vy: number; vz: number };
type Spring = { a: Body; b: Body; length: number; weight: number };
type Anchor = Pick<Body, "x" | "y" | "z">;

function seed(id: string) {
  let hash = 2166136261;
  for (let i = 0; i < id.length; i++) hash = Math.imul(hash ^ id.charCodeAt(i), 16777619);
  hash = Math.imul(hash ^ hash >>> 16, 0x85ebca6b);
  hash = Math.imul(hash ^ hash >>> 13, 0xc2b2ae35);
  return ((hash ^ hash >>> 16) >>> 0) / 4294967296;
}

export function forceLayout(nodes: GraphNode[], edges: GraphEdge[], previous: Map<string, Body>) {
  const range = Math.max(18, Math.sqrt(nodes.length) * 7);
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const scopes = new Map<string, string>();
  for (const node of nodes) {
    const path = node.data.path;
    if (node.type === "source_file" && path) scopes.set(node.id, path.includes("/") ? path.split("/").slice(0, -1).join("/") : ".");
  }
  for (const { source, target, type } of edges) {
    const scope = scopes.get(target);
    if (type === "defined_in" && scope && !scopes.has(source)) scopes.set(source, scope);
  }
  const scopeKeys = new Set(scopes.values());
  const anchors: Anchor[] = [];
  const positions = new Map(nodes.map(({ id }) => {
    const scope = scopes.get(id);
    const region = scope && scopeKeys.size > 1 ? scope : "";
    const anchor = region ? {
      x: (seed(region + "/scope-x") - .5) * range * .92,
      y: (seed(region + "/scope-y") - .5) * range * .71,
      z: (seed(region + "/scope-z") - .5) * range * .7,
    } : { x: 0, y: 0, z: 0 };
    anchors.push(anchor);
    const old = previous.get(id);
    const spread = region ? .64 : .94;
    return [id, old ?? { x: anchor.x + (seed(id) - .5) * range * spread,
      y: anchor.y + (seed(id + "/y") - .5) * range * spread,
      z: anchor.z + (seed(id + "/z") - .5) * range * spread, vx: 0, vy: 0, vz: 0 }] as const;
  }));
  const bodies = [...positions.values()];
  const springs: Spring[] = [];
  const degree = new Map<Body, number>();
  for (const { source, target, type, data } of edges) {
    const a = positions.get(source);
    const b = positions.get(target);
    if (!a || !b || a === b) continue;
    const outside = byId.get(target)?.type !== "internal_module" && type === "imports";
    const structural = type === "defined_in";
    springs.push({ a, b, length: outside ? 38 : structural ? 9 : 19,
      weight: (outside ? .024 : structural ? .13 : .08) * (data.resolution === "confirmed" ? 1 : .58) });
    degree.set(a, (degree.get(a) ?? 0) + 1);
    degree.set(b, (degree.get(b) ?? 0) + 1);
  }
  let tick = 0;

  function step() {
    const n = bodies.length;
    const samples = Math.min(n - 1, 20);
    const heat = Math.max(.12, 1 - tick / 98);
    for (const { a, b, length, weight } of springs) {
      const x = b.x - a.x, y = b.y - a.y, z = b.z - a.z;
      const distance = Math.hypot(x, y, z) || 1;
      const force = Math.max(-.8, Math.min(.8, (distance - length) * weight * heat
        / (distance * Math.sqrt(Math.max(degree.get(a)!, degree.get(b)!)))));
      a.vx += x * force; a.vy += y * force; a.vz += z * force;
      b.vx -= x * force; b.vy -= y * force; b.vz -= z * force;
    }
    const repulsion = 37 * Math.max(1, Math.sqrt(n / 28)) * heat;
    for (let i = 0; i < n; i++) {
      const a = bodies[i], anchor = anchors[i];
      for (let s = 0; s < samples; s++) {
        const offset = 1 + (n <= 21 ? s : (Math.imul(s + 1, 3571) + tick * 37) % (n - 1));
        const b = bodies[(i + offset) % n];
        const x = a.x - b.x, y = a.y - b.y, z = a.z - b.z;
        const squared = x * x + y * y + z * z + 5;
        const force = Math.min(.56, repulsion / (squared * Math.sqrt(squared)));
        a.vx += x * force; a.vy += y * force; a.vz += z * force;
      }
      a.vx = (a.vx - (a.x - anchor.x) * .007 * heat) * .76;
      a.vy = (a.vy - (a.y - anchor.y) * .007 * heat) * .76;
      a.vz = (a.vz - (a.z - anchor.z) * .007 * heat) * .76;
    }
    for (const a of bodies) {
      a.x += a.vx; a.y += a.vy; a.z += a.vz;
    }
    tick++;
  }
  return { positions, step, range };
}
