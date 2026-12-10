import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import gsap from "gsap";
import { forceLayout } from "./force-layout";
import { byNodeKindColor, type GraphEdge, type GraphNode } from "./graph-data";

export type UniverseData = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  selection: string;
  selectedEdges: Set<string>;
  risks: Map<string, string>;
};

const pointVertex = `
uniform float pixelRatio;
attribute vec3 tone;
attribute float diameter;
attribute float intensity;
varying vec3 vTone;
varying float vIntensity;
void main() {
  vec4 eye = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * eye;
  float distance = -eye.z;
  gl_PointSize = pixelRatio * diameter * clamp(86.0 / max(8.0, distance), .56, 1.3);
  vTone = tone;
  vIntensity = intensity * mix(1.0, .73, smoothstep(30.0, 230.0, distance));
}`;

const pointFragment = `
varying vec3 vTone;
varying float vIntensity;
void main() {
  float radius = length(gl_PointCoord - .5);
  if (radius > .5) discard;
  float core = 1.0 - smoothstep(.105, .18, radius);
  float halo = exp(-radius * radius * 22.0) * .30 * (1.0 - smoothstep(.30, .50, radius));
  gl_FragColor = vec4(mix(vTone, vec3(.96, .98, 1.0), core * .62), min(1.0, core + halo) * vIntensity);
}`;

const vertex = `
uniform vec2 viewport;
uniform float cameraNear;
attribute vec3 edgeStart;
attribute vec3 edgeEnd;
attribute vec4 edgeStyle;
varying float vAlong;
varying float vEmphasis;
varying float vUncertain;
varying float vDepth;
varying float vAcross;
void main() {
  vec4 a = modelViewMatrix * vec4(edgeStart, 1.0);
  vec4 b = modelViewMatrix * vec4(edgeEnd, 1.0);
  float start = edgeStyle.x, end = edgeStyle.y;
  float nearZ = -cameraNear;
  if (a.z > nearZ && b.z > nearZ) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  if (a.z > nearZ) {
    float t = (nearZ - a.z) / (b.z - a.z);
    a = mix(a, b, t);
    start = mix(start, end, t);
  }
  if (b.z > nearZ) {
    float t = (nearZ - a.z) / (b.z - a.z);
    b = mix(a, b, t);
    end = mix(start, end, t);
  }
  vec4 from = projectionMatrix * a;
  vec4 to = projectionMatrix * b;
  vec2 direction = (to.xy / to.w - from.xy / from.w) * viewport;
  vec2 normal = vec2(-direction.y, direction.x) / max(length(direction), .001);
  gl_Position = mix(from, to, position.x);
  gl_Position.xy += normal * position.y * mix(5.6, 9.0, edgeStyle.z) * gl_Position.w / viewport;
  vAlong = mix(start, end, position.x);
  vEmphasis = edgeStyle.z;
  vUncertain = edgeStyle.w;
  vDepth = -mix(a.z, b.z, position.x);
  vAcross = position.y;
}`;
const fragment = `
uniform float sweep;
varying float vAlong;
varying float vEmphasis;
varying float vUncertain;
varying float vDepth;
varying float vAcross;
void main() {
  float delta = sweep - vAlong;
  float pulse = exp(-max(0.0, delta) * 22.0) * smoothstep(-.055, 0.0, delta)
    * (1.0 - smoothstep(1.0, 1.23, sweep));
  float direction = mix(.70, 1.0, vAlong);
  float dash = mix(1.0, step(.21, fract(vAlong * 7.0)), vUncertain);
  vec3 color = mix(vec3(.51, .66, .85), vec3(.91, .73, .43), vEmphasis);
  float depth = mix(1.0, .62, smoothstep(35.0, 225.0, vDepth));
  float cross = abs(vAcross);
  float core = 1.0 - smoothstep(.12, .30, cross);
  float halo = exp(-cross * cross * 6.0) * (1.0 - smoothstep(.65, 1.0, cross));
  float alpha = (core * mix(.48, .88, vEmphasis) + halo * mix(.075, .18, vEmphasis)
    + pulse * halo * .22 * vEmphasis) * direction * depth * dash;
  color = mix(color, vec3(1.0, .92, .72), pulse * vEmphasis);
  gl_FragColor = vec4(color, alpha);
}`;

const loopSegments = 8;
const labelKinds = new Set(["algorithm", "protocol", "certificate"]);

export function createUniverse(host: HTMLElement, onSelect: (id: string) => void, onEdge: (id: string) => void) {
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("webgl2", { alpha: true, antialias: true, powerPreference: "low-power" });
  if (!context) return null;
  const renderer = new THREE.WebGLRenderer({ canvas, context, alpha: true, antialias: true });
  renderer.setClearAlpha(0);
  canvas.setAttribute("aria-hidden", "true");
  canvas.dataset.atlasSpaceCanvas = "";
  host.prepend(canvas);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, 1, .5, 1400);
  camera.position.set(22, 14, 69);
  const orbit = new OrbitControls(camera, canvas);
  orbit.enableDamping = false;
  orbit.zoomToCursor = true;
  orbit.minDistance = 5;
  orbit.maxDistance = 460;
  const stars = new THREE.ShaderMaterial({
    vertexShader: pointVertex, fragmentShader: pointFragment, transparent: true, depthWrite: false,
    uniforms: { pixelRatio: { value: 1 } },
  });
  const lines = new THREE.ShaderMaterial({
    vertexShader: vertex, fragmentShader: fragment, transparent: true, depthWrite: false,
    uniforms: { sweep: { value: -1 }, viewport: { value: new THREE.Vector2(1, 1) }, cameraNear: { value: camera.near } },
  });
  const labels = Array.from({ length: 7 }, () => {
    const label = document.createElement("span");
    label.className = "atlas-spatial-label";
    label.setAttribute("aria-hidden", "true");
    label.hidden = true;
    host.append(label);
    return label;
  });
  const ray = new THREE.Raycaster();
  ray.params.Line = { threshold: .32 };
  const pointer = new THREE.Vector2();
  const projection = new THREE.Vector3();
  const color = new THREE.Color();
  const preference = matchMedia("(prefers-reduced-motion: reduce)");

  let data: UniverseData = { nodes: [], edges: [], selection: "", selectedEdges: new Set(), risks: new Map() };
  let layout = forceLayout([], [], new Map());
  let points: THREE.Points | undefined;
  let wires: THREE.LineSegments | undefined;
  let ribbons: THREE.Mesh<THREE.InstancedBufferGeometry, THREE.ShaderMaterial> | undefined;
  let ribbonPositions: THREE.InstancedInterleavedBuffer | undefined;
  let wireIndices: string[] = [];
  let edgeIds = new Set<string>();
  let neighborhood = new Set<string>();
  let labelNodes: GraphNode[] = [];
  let nodeById = new Map<string, GraphNode>();
  let flight: gsap.core.Timeline | undefined;
  let sweep: gsap.core.Tween | undefined;
  let ticks = 0, frame = 0, width = 1, height = 1, last = 0, slow = 0, quality = 1;
  let active = true, visible = false, disposed = false, cameraKey = "";
  let hasRendered = false;
  let hovered = "";
  let start: [number, number] | null = null;
  let hasHighlight = false;

  function schedule() {
    if (!frame && active && visible && !document.hidden && !disposed) frame = requestAnimationFrame(draw);
  }

  function resize() {
    if (!host.clientWidth || !host.clientHeight) return;
    width = host.clientWidth;
    height = host.clientHeight;
    renderer.setPixelRatio(Math.min(devicePixelRatio, width < 600 ? 1.18 : 1.55) * quality);
    renderer.setSize(width, height, false);
    stars.uniforms.pixelRatio.value = renderer.getPixelRatio();
    lines.uniforms.viewport.value.set(width, height);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    schedule();
  }

  function drawLinks() {
    wires?.geometry.dispose();
    if (ribbons) {
      scene.remove(ribbons);
      ribbons.geometry.dispose();
    }
    const marked = (edge: GraphEdge) => data.selectedEdges.size ? data.selectedEdges.has(edge.id)
      : edge.source === data.selection || edge.target === data.selection;
    const count = data.edges.reduce((sum, edge) => sum + (edge.source === edge.target ? loopSegments : 1) * 2, 0);
    const endpoints = new Float32Array(count * 3);
    const pickerGeometry = new THREE.BufferGeometry();
    pickerGeometry.setAttribute("position", new THREE.BufferAttribute(endpoints, 3));
    wires = new THREE.LineSegments(pickerGeometry, lines);

    const geometry = new THREE.InstancedBufferGeometry();
    geometry.instanceCount = count / 2;
    geometry.setAttribute("position", new THREE.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 0, 1, 0, 1, 1, 0], 3));
    geometry.setIndex([0, 1, 2, 2, 1, 3]);
    ribbonPositions = new THREE.InstancedInterleavedBuffer(endpoints, 6).setUsage(THREE.DynamicDrawUsage);
    geometry.setAttribute("edgeStart", new THREE.InterleavedBufferAttribute(ribbonPositions, 3, 0));
    geometry.setAttribute("edgeEnd", new THREE.InterleavedBufferAttribute(ribbonPositions, 3, 3));
    const styles = new THREE.InstancedBufferAttribute(new Float32Array(count * 2), 4);
    geometry.setAttribute("edgeStyle", styles);
    hasHighlight = false;
    wireIndices = [];
    let offset = 0;
    for (const edge of data.edges) {
      const highlight = marked(edge);
      hasHighlight ||= highlight;
      const segments = edge.source === edge.target ? loopSegments : 1;
      for (let j = 0; j < segments; j++) {
        styles.setXYZW(offset++, j / segments, (j + 1) / segments, Number(highlight), Number(edge.data.resolution !== "confirmed"));
        wireIndices.push(edge.id, edge.id);
      }
    }
    ribbons = new THREE.Mesh(geometry, lines);
    ribbons.frustumCulled = false;
    scene.add(ribbons);
    host.dataset.spatialRoutes = String(data.edges.length);
  }

  function updateGeometry() {
    if (points) {
      const positions = points.geometry.getAttribute("position");
      data.nodes.forEach((node, i) => {
        const p = layout.positions.get(node.id)!;
        positions.setXYZ(i, p.x, p.y, p.z);
      });
      positions.needsUpdate = true;
    }
    if (!wires) return;
    const positions = wires.geometry.getAttribute("position");
    let offset = 0;
    for (const edge of data.edges) {
      const a = layout.positions.get(edge.source)!, b = layout.positions.get(edge.target)!;
      if (edge.source === edge.target) {
        for (let j = 0; j < loopSegments * 2; j++) {
          const angle = (Math.floor(j / 2) + j % 2) / loopSegments * Math.PI * 2;
          positions.setXYZ(offset++, a.x + 1.5 - Math.cos(angle) * 1.5, a.y + Math.sin(angle) * 1.5, a.z);
        }
      } else {
        positions.setXYZ(offset++, a.x, a.y, a.z);
        positions.setXYZ(offset++, b.x, b.y, b.z);
      }
    }
    if (ribbonPositions) ribbonPositions.needsUpdate = true;
    wires.geometry.computeBoundingSphere();
  }

  function paintLabels() {
    const used = new Set<string>();
    const queue = [nodeById.get(hovered), nodeById.get(data.selection), ...labelNodes];
    const occupied: [number, number, number][] = [];
    for (let i = 0, j = 0; i < labels.length; i++) {
      const label = labels[i];
      let node: GraphNode | undefined;
      while (j < queue.length && !node) {
        const candidate = queue[j++];
        if (candidate && !used.has(candidate.id)) node = candidate;
      }
      if (!node) { label.hidden = true; continue; }
      used.add(node.id);
      const p = layout.positions.get(node.id)!;
      projection.set(p.x, p.y, p.z).project(camera);
      const x = (projection.x * .5 + .5) * width;
      const y = (.5 - projection.y * .5) * height;
      const name = node.data.label;
      const labelWidth = Math.min(160, Math.max(32, name.length * 6.7 + 10));
      const side = 12;
      const left = x + side + labelWidth <= width - 6 ? x + side : Math.max(6, x - side - labelWidth);
      const emphasis = node.id === data.selection || node.id === hovered;
      label.hidden = Math.abs(projection.z) > 1 || x < 4 || x > width - 4 || y < 10 || y > height - 25
        || (!emphasis && occupied.some(([u, v, w]) => left < u + w && left + labelWidth > u && Math.abs(v - y) < 24));
      if (label.hidden) continue;
      occupied.push([left, y, labelWidth]);
      if (label.textContent !== name) label.textContent = name;
      label.dataset.emphasis = String(emphasis);
      label.style.transform = `translate(${left}px,${y - 20}px)`;
    }
  }

  function draw(time: number) {
    frame = 0;
    if (!active || !visible || document.hidden || disposed) return;
    if (ticks) {
      layout.step();
      ticks--;
      updateGeometry();
    }
    if (last && time - last > 30 && time - last < 190) slow++;
    if (slow === 14 && quality === 1) { quality = .74; resize(); }
    last = time;
    renderer.render(scene, camera);
    hasRendered = true;
    paintLabels();
    if (ticks || flight?.isActive()) schedule();
    else last = 0;
  }

  function travel(target: THREE.Vector3, end: THREE.Vector3, animate: boolean) {
    flight?.kill();
    if (animate && active && hasRendered && !preference.matches) {
      flight = gsap.timeline({ defaults: { duration: .76, ease: "power3.inOut" }, onUpdate: () => { orbit.update(); schedule(); } });
      flight.to(camera.position, { x: end.x, y: end.y, z: end.z }, 0)
        .to(orbit.target, { x: target.x, y: target.y, z: target.z }, 0);
    } else {
      camera.position.copy(end);
      orbit.target.copy(target);
      orbit.update();
      schedule();
    }
  }

  function fit(animate = true) {
    if (!layout.positions.size) return;
    const extent = Math.max(20, layout.range) * Math.max(1, .94 / camera.aspect);
    travel(new THREE.Vector3(), new THREE.Vector3(extent * .46, extent * .29, extent * 1.11), animate);
  }

  function focus(id: string) {
    const node = layout.positions.get(id);
    if (!node) return;
    const target = new THREE.Vector3(node.x, node.y, node.z);
    const direction = camera.position.clone().sub(orbit.target).normalize();
    travel(target, target.clone().addScaledVector(direction, 31), true);
  }

  function setData(next: UniverseData, key: string) {
    const changed = layout.positions.size !== next.nodes.length || next.nodes.some((node) => !layout.positions.has(node.id))
      || edgeIds.size !== next.edges.length || next.edges.some((edge) => !edgeIds.has(edge.id));
    const changesView = cameraKey !== key;
    const selectionChanged = data.selection !== next.selection;
    const routeChanged = data.selectedEdges.size !== next.selectedEdges.size || [...next.selectedEdges].some((id) => !data.selectedEdges.has(id));
    data = next;
    if (changed) {
      edgeIds = new Set(data.edges.map((edge) => edge.id));
      layout = forceLayout(data.nodes, data.edges, layout.positions);
      nodeById = new Map(data.nodes.map((node) => [node.id, node]));
      labelNodes = data.nodes.filter((node) => labelKinds.has(node.type)).slice(0, 7);
      if (points) {
        scene.remove(points);
        points.geometry.dispose();
      }
      const count = data.nodes.length;
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(count * 3), 3).setUsage(THREE.DynamicDrawUsage));
      geometry.setAttribute("tone", new THREE.BufferAttribute(new Float32Array(count * 3), 3));
      geometry.setAttribute("diameter", new THREE.BufferAttribute(new Float32Array(count), 1));
      geometry.setAttribute("intensity", new THREE.BufferAttribute(new Float32Array(count), 1));
      points = new THREE.Points(geometry, stars);
      points.frustumCulled = false;
      points.renderOrder = 1;
      scene.add(points);
      const warm = preference.matches || !active || !hasRendered ? 72 : 15;
      for (let i = 0; i < warm; i++) layout.step();
      ticks = 72 - warm;
    }
    neighborhood = new Set(data.edges.filter((edge) => edge.source === data.selection || edge.target === data.selection)
      .flatMap((edge) => [edge.target, edge.source]));
    if (points) {
      const tone = points.geometry.getAttribute("tone");
      const diameter = points.geometry.getAttribute("diameter");
      const intensity = points.geometry.getAttribute("intensity");
      data.nodes.forEach((node, i) => {
        const risk = data.risks.get(node.id);
        const selected = node.id === data.selection;
        color.setStyle(selected ? "#f1c981" : risk === "immediate" ? "#fa8295" : risk === "high" ? "#eda961" : byNodeKindColor(node.type), THREE.LinearSRGBColorSpace);
        tone.setXYZ(i, color.r, color.g, color.b);
        diameter.setX(i, selected ? 31 : risk || labelKinds.has(node.type) ? 23 : 17);
        intensity.setX(i, data.selection && !selected && !neighborhood.has(node.id) ? .62 : 1);
      });
      tone.needsUpdate = diameter.needsUpdate = intensity.needsUpdate = true;
    }
    host.dataset.spatialNodes = String(data.nodes.length);
    drawLinks();
    updateGeometry();
    if (selectionChanged || routeChanged) {
      sweep?.kill();
      lines.uniforms.sweep.value = -1;
      if (hasHighlight && active && hasRendered && !preference.matches) {
        sweep = gsap.to(lines.uniforms.sweep, { value: 1.23, startAt: { value: -.05 },
          duration: 1.05, ease: "power1.inOut", onUpdate: schedule });
      }
    }
    if (selectionChanged && data.selection) focus(data.selection);
    else if (changesView) fit(Boolean(cameraKey));
    cameraKey = key;
    schedule();
  }

  function pick(event: PointerEvent) {
    const bounds = canvas.getBoundingClientRect();
    pointer.set((event.clientX - bounds.left) / bounds.width * 2 - 1, 1 - (event.clientY - bounds.top) / bounds.height * 2);
    let hit: string | undefined;
    let nearest = event.pointerType === "touch" ? 18 : 11;
    for (const node of data.nodes) {
      const p = layout.positions.get(node.id)!;
      projection.set(p.x, p.y, p.z).project(camera);
      if (Math.abs(projection.z) > 1) continue;
      const distance = Math.hypot((projection.x - pointer.x) * bounds.width / 2, (projection.y - pointer.y) * bounds.height / 2);
      if (distance < nearest) { hit = node.id; nearest = distance; }
    }
    if (hit) return { node: hit };
    ray.setFromCamera(pointer, camera);
    const segment = wires ? ray.intersectObject(wires, false)[0]?.index : undefined;
    return { edge: segment === undefined ? undefined : wireIndices[segment] };
  }

  const down = (event: PointerEvent) => { if (event.button === 0) start = [event.clientX, event.clientY]; };
  const up = (event: PointerEvent) => {
    if (start && Math.hypot(event.clientX - start[0], event.clientY - start[1]) < 5) {
      const hit = pick(event);
      if (hit.node) onSelect(hit.node);
      else if (hit.edge) onEdge(hit.edge);
    }
    start = null;
  };
  const move = (event: PointerEvent) => {
    if (start || event.pointerType === "touch") return;
    const hit = pick(event);
    hovered = hit.node ?? "";
    canvas.style.cursor = hit.node || hit.edge ? "pointer" : "";
    schedule();
  };
  const leave = () => { start = null; hovered = ""; schedule(); };
  const stopFlight = () => { flight?.kill(); schedule(); };
  const onPreference = () => {
    if (preference.matches) {
      flight?.progress(1).kill();
      sweep?.progress(1).kill();
      while (ticks) { layout.step(); ticks--; }
      drawLinks();
      updateGeometry();
    }
    schedule();
  };
  const resizeObserver = new ResizeObserver(resize);
  const intersection = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; last = 0; schedule(); });
  resizeObserver.observe(host);
  intersection.observe(host);
  canvas.addEventListener("pointerdown", down);
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerleave", leave);
  canvas.addEventListener("pointercancel", leave);
  orbit.addEventListener("change", schedule);
  orbit.addEventListener("start", stopFlight);
  document.addEventListener("visibilitychange", schedule);
  preference.addEventListener("change", onPreference);
  resize();

  return { setData, fit, show(next: boolean) {
    active = next;
    if (next) {
      resize();
      schedule();
    } else {
      hasRendered = false;
      flight?.progress(1).kill();
      sweep?.progress(1).kill();
      if (ticks) {
        while (ticks) { layout.step(); ticks--; }
        updateGeometry();
      }
    }
  }, dispose() {
    disposed = true;
    cancelAnimationFrame(frame);
    flight?.kill();
    sweep?.kill();
    orbit.dispose();
    resizeObserver.disconnect();
    intersection.disconnect();
    document.removeEventListener("visibilitychange", schedule);
    preference.removeEventListener("change", onPreference);
    points?.geometry.dispose();
    wires?.geometry.dispose();
    ribbons?.geometry.dispose();
    stars.dispose();
    lines.dispose();
    labels.forEach((label) => label.remove());
    renderer.dispose();
    canvas.remove();
  } };
}
