import {
  AdditiveBlending, BufferAttribute, BufferGeometry, DataTexture, LineSegments, Mesh, PerspectiveCamera,
  PlaneGeometry, Points, Scene, ShaderMaterial, Vector2, Vector4, WebGLRenderer, type Texture,
} from "three";
import { between, graph, latticeLinks, links, nodeRisk, tau, type Point } from "./core-geometry";
import { fragmentShader, vertexShader, wordmarkFragment, wordmarkVertex } from "./core-shaders";
import { createFragmentAtlas, sampleWordmark } from "./core-type";

const desktopCount = 24_800;
const mobileCount = 8_800;
const vortexRadiansPerSecond = .17;
// A steady 30 Hz callback cadence is supported. Leave room for scheduler jitter.
const slowFrameThreshold = 1000 / 30 + 4;

function samples(count: number, lines: boolean): BufferGeometry {
  const buffers = Array.from({ length: 5 }, () => new Float32Array(count * 3));
  let state = 16807;
  const random = () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
  const write = (index: number, start: Point, network: Point, grid: Point, end: Point, meta: Point) => {
    const offset = index * 3;
    buffers[0].set(start, offset);
    buffers[1].set(network, offset);
    buffers[2].set(grid, offset);
    buffers[3].set(end, offset);
    buffers[4].set(meta, offset);
  };

  for (let i = 0; i < count; i++) {
    const seed = random();
    const t = random();
    const angle = t * tau;
    if (lines) {
      const segment = Math.floor(i / 2);
      const [a, b, risk] = links[segment % links.length];
      const edge = latticeLinks[segment];
      const endpoint = i % 2;
      write(i, graph[a], graph[endpoint ? b : a], edge[endpoint], graph[a], [.65, risk, Number(segment >= links.length)]);
      continue;
    }
    const orbit = random();
    const noise = random() - .5;
    const core: Point = [angle, orbit, noise];
    const [a, b, edgeRisk] = links[Math.floor(random() * links.length)];
    const [u, v] = latticeLinks[Math.floor(random() * latticeLinks.length)];
    const finale: Point = [angle, random(), -noise];
    if (seed < .095) {
      const near = seed < .018;
      const distance = (near ? 2.65 : 3.02) + Math.pow(random(), .67) * (near ? 4.7 : 5.6);
      const depth = near ? .95 + Math.abs(noise) * 2.2 : -1.95 - Math.abs(noise) * 6.4;
      const dust: Point = [Math.cos(angle) * distance, Math.sin(angle) * distance * .97, depth];
      write(i, dust, dust, dust, dust, [seed, 0, near ? 2 : 1]);
      continue;
    }
    const nodeIndex = Math.floor(random() * graph.length);
    const atNode = random() < .57;
    const graphPoint = atNode ? graph[nodeIndex] : between(graph[a], graph[b], t);
    const perturbation = atNode ? .18 + .08 * Number(nodeRisk[nodeIndex] === 4) : .032;
    const phi = random() * tau;
    const r = Math.sqrt(random()) * perturbation;
    const network: Point = [graphPoint[0] + Math.cos(phi) * r, graphPoint[1] + Math.sin(phi) * r, graphPoint[2] + noise * .4];
    const grid = between(u, v, random() < .39 ? Math.round(t) : t);
    grid[0] += noise * .115;
    grid[1] += (random() - .5) * .115;
    grid[2] += (random() - .5) * .16;
    write(i, core, network, grid, finale, [seed, atNode ? nodeRisk[nodeIndex] : edgeRisk, 0]);
  }

  const geometry = new BufferGeometry();
  ["position", "aGraph", "aLattice", "aFinale", "aMeta"].forEach((name, i) => {
    geometry.setAttribute(name, new BufferAttribute(buffers[i], 3));
  });
  return geometry;
}

export function createCore(
  canvas: HTMLCanvasElement, stage: HTMLElement, glyphs: HTMLElement[],
  wordmark: HTMLElement | null, onWordmarkReady: (fallbackVisible: boolean) => void,
) {
  const context = canvas.getContext("webgl2", { alpha: true, antialias: false, powerPreference: "low-power" });
  if (!context) return null;

  const renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: false });
  const coarse = matchMedia("(pointer: coarse)");
  const scene = new Scene();
  const camera = new PerspectiveCamera(37, 1, .1, 30);
  camera.position.set(0, -.11, 8.7);

  const state = { stage: 0, truck: 0, lift: -.11, dolly: 8.7, roll: 0, dive: 0, titleIntro: 0 };
  const atlas = createFragmentAtlas();
  let wordMask: Texture = new DataTexture(new Uint8Array(4), 1, 1);
  wordMask.needsUpdate = true;
  const uniforms = {
    uStage: { value: 0 }, uDive: { value: 0 }, uTime: { value: 0 }, uOrbitPhase: { value: 0 }, uDpr: { value: 1 },
    uAspect: { value: 1 }, uPointer: { value: new Vector2(0, 0) }, uForce: { value: 0 },
    uTitleIntro: { value: 0 }, uHasWord: { value: 0 }, uAtlas: { value: atlas },
    uWordMask: { value: wordMask }, uWordRect: { value: new Vector4(0, 0, 1, 1) },
    uResolution: { value: new Vector2(1, 1) },
  };
  const geometry = samples(coarse.matches ? mobileCount : desktopCount, false);
  const wordPositions = new Float32Array(geometry.getAttribute("position").count * 3);
  const wordAttribute = new BufferAttribute(wordPositions, 3);
  geometry.setAttribute("aWord", wordAttribute);
  const wire = samples(latticeLinks.length * 2, true);
  const options = { uniforms, vertexShader, fragmentShader, transparent: true, blending: AdditiveBlending, depthWrite: false };
  const dotsMaterial = new ShaderMaterial(options);
  const wireMaterial = new ShaderMaterial({ ...options, defines: { QY_LINES: 1 } });
  const titleGeometry = new PlaneGeometry(1, 1);
  const titleMaterial = new ShaderMaterial({ uniforms, transparent: true, depthTest: false, depthWrite: false,
    vertexShader: wordmarkVertex, fragmentShader: wordmarkFragment });
  const title = new Mesh(titleGeometry, titleMaterial);
  const dots = new Points(geometry, dotsMaterial);
  const edges = new LineSegments(wire, wireMaterial);
  dots.frustumCulled = edges.frustumCulled = title.frustumCulled = false;
  title.visible = false;
  title.renderOrder = 1;
  dots.renderOrder = 2;
  scene.add(edges, title, dots);

  const target = new Vector2();
  const trails = glyphs.map(() => new Vector2());
  let frame = 0;
  const initialRect = stage.getBoundingClientRect();
  let visible = initialRect.width > 0 && initialRect.height > 0
    && initialRect.bottom > 0 && initialRect.top < window.innerHeight
    && initialRect.right > 0 && initialRect.left < window.innerWidth;
  let lost = false;
  let suspended = false;
  let width = 0;
  let height = 0;
  let force = 0;
  let targetForce = 0;
  let lastTick = 0;
  let lastRender = 0;
  let activeUntil = 0;
  let time = 0;
  let touchTimer = 0;
  let warmupTimer = 0;
  let slowFrames = 0;
  let degraded = false;
  let ready = false;
  let showingTrail = false;
  let disposed = false;
  let fontsReady = document.fonts.status === "loaded";
  let wordLayout = "";
  let warmedShaders = false;

  function updateWordmark() {
    if (!fontsReady || !width || !height || !wordmark || disposed) return;
    const dimensions = `${width}/${height}`;
    if (dimensions === wordLayout) return;
    try {
      const sample = sampleWordmark(wordmark, stage.getBoundingClientRect(), wordPositions, geometry.getAttribute("aMeta").array);
      if (!sample) {
        uniforms.uHasWord.value = 0;
        wordLayout = "";
        delete stage.dataset.wordmark;
        return;
      }
      wordMask.dispose();
      wordMask = sample.map;
      uniforms.uWordMask.value = wordMask;
      uniforms.uWordRect.value.copy(sample.rect);
      uniforms.uHasWord.value = 1;
      wordAttribute.needsUpdate = true;
      wordLayout = dimensions;
      wake();
    } catch {
      uniforms.uHasWord.value = 0;
      wordLayout = "";
      delete stage.dataset.wordmark;
    }
  }

  function resize() {
    width = stage.clientWidth;
    height = stage.clientHeight;
    if (!width || !height) return;
    const constrained = coarse.matches || width < 760;
    const density = constrained
      ? degraded ? 3_300 : mobileCount
      : degraded ? 8_400 : desktopCount;
    const count = Math.min(geometry.getAttribute("position").count, density);
    const dpr = Math.min(window.devicePixelRatio || 1, degraded ? 1 : constrained ? 1.25 : 1.55);
    geometry.setDrawRange(0, count);
    renderer.setPixelRatio(dpr);
    renderer.setSize(width, height, false);
    renderer.getDrawingBufferSize(uniforms.uResolution.value);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    scene.scale.setScalar(Math.min(1.09, camera.aspect * 1.05));
    uniforms.uAspect.value = camera.aspect;
    uniforms.uDpr.value = dpr;
    stage.dataset.particles = String(count);
    updateWordmark();
    if (!ready) wake();
    else requestFrame();
  }

  function warmShaders() {
    if (warmedShaders || disposed || lost || suspended) return;
    warmedShaders = true;
    const prevEdges = edges.visible;
    const prevTitle = title.visible;
    edges.visible = true;
    title.visible = true;
    const pending = renderer.compileAsync(scene, camera);
    edges.visible = prevEdges;
    title.visible = prevTitle;
    void pending.catch(() => {});
  }

  function requestFrame() {
    if (!frame && visible && !lost && !suspended && !document.hidden) frame = requestAnimationFrame(tick);
  }

  function wake() {
    activeUntil = performance.now() + (coarse.matches ? 750 : 1200);
    requestFrame();
  }

  function stop() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    lastTick = lastRender = 0;
    slowFrames = 0;
  }

  function tick(now: number) {
    frame = 0;
    if (!width || !height) return;
    const since = lastTick ? now - lastTick : 16;
    lastTick = now;
    const moving = now < activeUntil || Math.abs(force - targetForce) > .003 || (!coarse.matches && (state.stage < .5 || state.stage > 3.98));
    const interval = coarse.matches || degraded ? (moving ? 30 : 46) : moving ? 14 : 30;
    if (lastRender && now - lastRender < interval) {
      requestFrame();
      return;
    }

    if (ready && !degraded && lastRender && since > slowFrameThreshold) slowFrames++;
    else slowFrames = Math.max(0, slowFrames - 1);
    if (slowFrames >= 18) {
      degraded = true;
      resize();
    }

    const elapsed = lastRender ? (now - lastRender) / 1000 : 0;
    const dt = lastRender ? Math.min(elapsed, .05) : .016;
    lastRender = now;
    const weight = 1 - Math.exp(-dt * 9);
    time += dt;
    // Keep the rotation independent of the render throttle and the radial drift clock.
    uniforms.uOrbitPhase.value = (uniforms.uOrbitPhase.value + Math.min(elapsed, .2) * vortexRadiansPerSecond) % tau;
    force += (targetForce - force) * weight;
    if (force < .003) force = 0;
    uniforms.uPointer.value.lerp(target, weight);
    uniforms.uForce.value = force;
    uniforms.uTime.value = time;
    uniforms.uStage.value = state.stage;
    uniforms.uDive.value = state.dive;
    uniforms.uTitleIntro.value = state.titleIntro;
    camera.position.set(state.truck * Math.min(1, camera.aspect ** 2), state.lift, state.dolly);
    camera.rotation.z = state.roll;
    edges.visible = state.stage > .43 && state.stage < 3.99;
    title.visible = uniforms.uHasWord.value === 1 && state.titleIntro > .68 && state.stage < .28;

    if (!coarse.matches && (force > 0 || showingTrail)) {
      showingTrail = force > 0;
      glyphs.forEach((glyph, index) => {
        const point = trails[index];
        point.lerp(index ? trails[index - 1] : target, weight * (.77 - index * .09));
        const x = (point.x + 1) * .5 * width + 14 + index * 6;
        const y = (1 - point.y) * .5 * height + 13 + index * 9;
        glyph.style.transform = `translate3d(${x}px,${y}px,0)`;
        glyph.style.opacity = String(force * (.64 - .12 * index));
      });
    }

    renderer.render(scene, camera);
    if (!ready && !lost) {
      ready = true;
      stage.dataset.scene = "webgl";
      if (!warmedShaders && !warmupTimer) {
        warmupTimer = window.setTimeout(() => {
          warmupTimer = 0;
          warmShaders();
        }, 0);
      }
    }
    if (!lost && uniforms.uHasWord.value && stage.dataset.wordmark !== "particles") {
      const heading = wordmark?.parentElement;
      const fallbackVisible = !heading || Number.parseFloat(getComputedStyle(heading).opacity) > .32;
      stage.dataset.wordmark = "particles";
      onWordmarkReady(fallbackVisible);
    }
    requestFrame();
  }

  function move(event: PointerEvent) {
    if (!visible || lost || suspended || (event.pointerType === "touch" && event.type !== "pointerdown")) return;
    const bounds = stage.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    if (x < 0 || x > bounds.width || y < 0 || y > bounds.height) return;
    target.set(x / bounds.width * 2 - 1, 1 - y / bounds.height * 2);
    if (!force && !targetForce) {
      uniforms.uPointer.value.copy(target);
      trails.forEach((point) => point.copy(target));
    }
    targetForce = event.pointerType === "touch" ? .66 : 1;
    if (event.pointerType === "touch") {
      window.clearTimeout(touchTimer);
      touchTimer = window.setTimeout(release, 230);
    }
    wake();
  }

  function release() {
    window.clearTimeout(touchTimer);
    targetForce = 0;
    wake();
  }

  const visibility = () => {
    if (!visible || document.hidden) {
      stop();
      window.clearTimeout(touchTimer);
      targetForce = force = 0;
      glyphs.forEach((glyph) => { glyph.style.opacity = "0"; });
    } else wake();
  };
  const observe = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; visibility(); });
  const size = new ResizeObserver(resize);
  const contextLoss = (event: Event) => {
    event.preventDefault();
    stop();
    window.clearTimeout(warmupTimer);
    warmupTimer = 0;
    lost = true;
    ready = false;
    warmedShaders = false;
    stage.dataset.scene = "fallback";
    delete stage.dataset.wordmark;
  };
  const contextRestore = () => {
    lost = false;
    resize();
    wake();
  };
  renderer.debug.onShaderError = () => contextLoss(new Event("webglcontextlost"));

  observe.observe(stage);
  size.observe(stage);
  if (!fontsReady) {
    const onFontsReady = () => {
      if (disposed || fontsReady) return;
      fontsReady = true;
      updateWordmark();
    };
    const wordFont = wordmark ? getComputedStyle(wordmark) : null;
    if (wordFont) {
      void document.fonts.load(`${wordFont.fontWeight} ${wordFont.fontSize} ${wordFont.fontFamily}`, wordmark?.textContent || "Qyphra")
        .then(onFontsReady, onFontsReady);
    }
    void document.fonts.ready.then(onFontsReady);
  }
  document.addEventListener("visibilitychange", visibility);
  document.addEventListener("pointermove", move, { passive: true });
  document.addEventListener("pointerdown", move, { passive: true });
  document.addEventListener("pointercancel", release);
  document.documentElement.addEventListener("pointerleave", release);
  canvas.addEventListener("webglcontextlost", contextLoss);
  canvas.addEventListener("webglcontextrestored", contextRestore);

  return {
    state,
    wake,
    suspend(value: boolean) {
      suspended = value;
      if (value) {
        stop();
        window.clearTimeout(touchTimer);
        window.clearTimeout(warmupTimer);
        warmupTimer = 0;
        targetForce = force = 0;
        ready = false;
        delete stage.dataset.scene;
        delete stage.dataset.wordmark;
        glyphs.forEach((glyph) => { glyph.style.opacity = "0"; });
      } else wake();
    },
    dispose() {
      disposed = true;
      stop();
      window.clearTimeout(touchTimer);
      window.clearTimeout(warmupTimer);
      warmupTimer = 0;
      observe.disconnect();
      size.disconnect();
      document.removeEventListener("visibilitychange", visibility);
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerdown", move);
      document.removeEventListener("pointercancel", release);
      document.documentElement.removeEventListener("pointerleave", release);
      canvas.removeEventListener("webglcontextlost", contextLoss);
      canvas.removeEventListener("webglcontextrestored", contextRestore);
      glyphs.forEach((glyph) => { glyph.style.opacity = "0"; });
      geometry.dispose();
      wire.dispose();
      titleGeometry.dispose();
      dotsMaterial.dispose();
      wireMaterial.dispose();
      titleMaterial.dispose();
      wordMask.dispose();
      atlas.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      delete stage.dataset.scene;
      delete stage.dataset.particles;
      delete stage.dataset.wordmark;
    },
  };
}
