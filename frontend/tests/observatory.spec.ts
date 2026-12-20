import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import type { Graph } from "../src/lib/api";
import { assessmentContexts, projectGraph, type GraphEdge, type GraphNode } from "../src/components/observatory/graph-data";
import { signInFixture } from "./auth-fixture";

const root = fileURLToPath(new URL("../../", import.meta.url));

function repository(size: number) {
  return execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
stream = io.BytesIO()
with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
    archive.writestr("core.py", "import hashlib\\nhashlib.md5(b'fixture')\\n")
    archive.writestr("consumer.py", "import core\\n")
    archive.writestr("services/worker.py", "import consumer\\n")
    archive.writestr("services/audit.py", "import core\\n")
    for i in range(int(sys.argv[1])):
        library = "math" if i < 48 else ("collections", "decimal", "json", "itertools", "pathlib")[i % 5]
        archive.writestr(f"units/item_{i:04}.py", f"import {library}\\n")
    if int(sys.argv[1]):
        archive.writestr("zz_probe.py", "import sys\\n")
sys.stdout.buffer.write(stream.getvalue())
`, String(size)], { cwd: root });
}

async function upload(page: Page, size = 0, drop = false, capture?: string) {
  await signInFixture(page);
  await page.goto("/workspace/new");
  await expect(page.getByRole("button", { name: "Upload and scan" })).toBeEnabled();
  if (capture && process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: capture });
  const buffer = repository(size);
  if (drop) {
    const payload = await page.evaluateHandle((data) => {
      const transfer = new DataTransfer();
      transfer.items.add(new File([Uint8Array.from(data)], "atlas.zip", { type: "application/zip" }));
      return transfer;
    }, [...buffer]);
    const target = page.locator("label[for=archive]");
    await target.dispatchEvent("dragenter", { dataTransfer: payload });
    await expect(target).toHaveAttribute("data-dragging", "true");
    await target.dispatchEvent("drop", { dataTransfer: payload });
    await payload.dispose();
  } else {
    await page.getByLabel("Repository ZIP").setInputFiles({ name: "atlas.zip", mimeType: "application/zip", buffer });
  }
  await expect(page.getByText("atlas.zip")).toBeVisible();
  await page.getByRole("button", { name: "Upload and scan" }).click();
  await expect(page).toHaveURL(/\/workspace\/scans\/[a-f\d-]{36}$/);
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible({ timeout: 22_000 });
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Dependency explorer" }).click();
  return page.getByRole("region", { name: "Dependency Explorer", exact: true });
}

test.use({ video: process.env.QYPHRA_ATLAS_RECORD === "1" ? "on" : "off" });

test("projects original edges and attaches each certificate assessment to the correct asset role", () => {
  const nodes: GraphNode[] = [
    { id: "file", type: "source_file", data: { label: "cert.pem", path: "cert.pem" } },
    { id: "cert", type: "certificate", data: { label: "Certificate", finding_id: "finding" } },
    { id: "rsa", type: "algorithm", data: { label: "RSA" } },
    { id: "ecdsa", type: "algorithm", data: { label: "ECDSA" } },
    { id: "module", type: "internal_module", data: { label: "crypto" } },
    { id: "missing", type: "unresolved_dependency", data: { label: "missing" } },
    { id: "subject", type: "risk_assessment", data: {
      label: "RSA subject key", finding_id: "finding", assessment_id: "finding/certificate_subject_key",
      assessment_role: "certificate_subject_key", priority_score: 70,
    } },
    { id: "signature", type: "risk_assessment", data: {
      label: "ECDSA issuer signature", finding_id: "finding", assessment_id: "finding/certificate_signature",
      assessment_role: "certificate_signature",
    } },
  ];
  const certificateEvidence = { path: "cert.pem", line: 1, column: 1, construct: "certificate",
    relative_level: 0, aliases: [], finding_id: "finding", occurrence_ref: "occurrence" };
  const confirmed = { resolution: "confirmed", confidence: 1, rationale: "Parsed certificate", evidence: certificateEvidence } as const;
  const edges: GraphEdge[] = [
    { id: "contains", source: "file", target: "cert", type: "contains_certificate", data: confirmed },
    { id: "subject-key", source: "cert", target: "rsa", type: "subject_key_algorithm", data: confirmed },
    { id: "issuer-signature", source: "cert", target: "ecdsa", type: "certificate_signature_algorithm", data: confirmed },
    { id: "subject-assessment", source: "cert", target: "subject", type: "assessed_by", data: confirmed },
    { id: "signature-assessment", source: "cert", target: "signature", type: "assessed_by", data: confirmed },
    { id: "import", source: "module", target: "missing", type: "imports", data: {
      resolution: "unresolved", confidence: .25, rationale: "No local declaration",
      evidence: { path: "crypto.py", line: 3, column: 8, construct: "import", specifier: "missing", aliases: ["m"], relative_level: 0 },
    } },
  ];
  const graph = { nodes, edges };
  const snapshot = structuredClone(graph);
  const projection = projectGraph(graph);
  expect(graph).toEqual(snapshot);
  expect(projection.nodes.map((node) => node.id)).toEqual(["file", "cert", "rsa", "ecdsa", "module", "missing"]);
  expect(projection.edges.map((edge) => edge.id)).toEqual(["contains", "subject-key", "issuer-signature", "import"]);
  for (const edge of projection.edges) expect(edge).toBe(edges.find(({ id }) => id === edge.id));
  const contexts = assessmentContexts(projection);
  expect(contexts.get("cert")?.map(({ edge }) => edge.id)).toEqual(["subject-assessment", "signature-assessment"]);
  expect(contexts.get("rsa")?.map(({ node }) => node.id)).toEqual(["subject"]);
  expect(contexts.get("ecdsa")?.map(({ node }) => node.id)).toEqual(["signature"]);
  expect(contexts.get("file")).toBeUndefined();
  expect(contexts.get("rsa")?.[0].node.data.priority_score).toBe(70);
  expect(contexts.get("rsa")?.[0].edge).toBe(edges[3]);
});

test("maps real groups, drills into a file and traces an asset in map and list views", async ({ page, isMobile }, info) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  const atlas = await upload(page, 0, !isMobile, info.outputPath("intake.png"));
  const graph = atlas.getByRole("region", { name: "Dependency graph", exact: true });
  const controls = atlas.getByRole("navigation", { name: "Exploration level" });
  await expect(controls.getByRole("button", { name: "Repository" })).toHaveAttribute("aria-current", "step");
  await expect(atlas.locator(".atlas-footer").getByRole("status")).toContainText(/groups · .* mapped relationships/);
  await expect(atlas.getByRole("navigation", { name: "Exploration level" })).toHaveCount(1);
  await expect(page.getByRole("navigation", { name: "Workspace navigation" })).toHaveCount(1);
  if (!isMobile) await expect(graph.locator(".atlas-node")).toHaveCount(4);
  else await expect(graph.getByRole("region", { name: "Repository folders" })).toBeVisible();
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("repository.png") });
  if (!isMobile) {
    const group = graph.getByRole("button", { name: /Repository root, .* modules/ });
    await group.focus();
    await page.keyboard.press("Enter");
    await expect(controls.getByRole("button", { name: "Module" })).toHaveAttribute("aria-current", "step");
    await controls.getByRole("button", { name: "Repository" }).click();
  }

  await atlas.getByRole("button", { name: "List view" }).click();
  await graph.getByRole("region", { name: "Map relationships" }).getByRole("button", { name: /services\/ → Repository root/ }).click();
  const route = atlas.getByRole("complementary", { name: "Relationship evidence" });
  await expect(route.getByRole("heading", { name: "2 source relationships" })).toBeVisible();
  await route.getByText("services.worker → consumer", { exact: true }).click();
  await expect(route.getByText("services/worker.py:1:8", { exact: true })).toBeVisible();

  await graph.getByRole("button", { name: /Repository root.*modules/ }).click();
  await expect(controls.getByRole("button", { name: "Module" })).toHaveAttribute("aria-current", "step");
  await graph.getByRole("button", { name: "core Module", exact: true }).click();
  await atlas.getByRole("button", { name: "Show files" }).click();
  await expect(graph.getByRole("button", { name: "core.py Source file", exact: true })).toBeVisible();
  if (!isMobile) await atlas.getByRole("button", { name: "2D map view" }).click();
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.waitForTimeout(460);
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("module.png") });

  await atlas.getByRole("searchbox").fill("md5");
  await atlas.getByRole("list", { name: "Matching nodes" }).getByRole("button", { name: "MD5 Algorithm", exact: true }).click();
  await expect(controls.getByRole("button", { name: "Asset" })).toHaveAttribute("aria-current", "step");
  const inspector = atlas.getByRole("complementary", { name: "Evidence inspector" });
  await expect(inspector.getByRole("heading", { name: "Structural blast radius" })).toBeVisible();
  await expect(inspector.getByText("4 modules · 3 confirmed structural dependents")).toBeVisible();
  await expect(inspector.getByText("Runtime impact · unknown")).toBeVisible();
  await inspector.getByText("Source modules (1)", { exact: true }).click();
  await expect(inspector.getByRole("button", { name: "core", exact: true })).toBeVisible();
  await inspector.getByText("Confirmed structural dependents (3)", { exact: true }).click();
  await expect(inspector.getByRole("button", { name: "services.worker", exact: true }).first()).toBeVisible();
  await inspector.getByRole("heading", { name: "Risk and migration (1)" }).locator("..").getByText(/MD5.*core.py:2/).click();
  await expect(inspector.getByText(/Assessment confidence/)).toBeVisible();
  await expect(inspector.getByText(/Alternatives.*SHA-256/)).toBeVisible();
  await inspector.getByText("Source evidence", { exact: true }).first().click();
  await expect(inspector.locator(".inspector-relationships").getByText("core.py:2:1", { exact: true }).first()).toBeVisible();

  await atlas.getByRole("button", { name: "Fullscreen graph" }).click();
  const fullscreen = page.getByRole("dialog", { name: "Dependency map" });
  await expect(fullscreen).toBeVisible();
  await fullscreen.getByRole("button", { name: "Isolate neighbourhood" }).click();
  await expect(fullscreen.getByRole("button", { name: "Restore context" })).toHaveAttribute("aria-pressed", "true");
  await fullscreen.getByRole("combobox", { name: "Relationship direction" }).selectOption("outgoing");
  await expect(fullscreen.locator(".atlas-footer").getByRole("status")).toContainText("1 node · 0 mapped relationships");
  await fullscreen.getByRole("combobox", { name: "Relationship direction" }).selectOption("incoming");
  await expect(fullscreen.locator(".atlas-footer").getByRole("status")).toContainText("2 nodes · 1 mapped relationship");
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.waitForTimeout(480);
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("asset.png") });
  if (isMobile) await fullscreen.getByRole("button", { name: "Exit fullscreen" }).click();
  else await page.keyboard.press("Escape");
  await expect(fullscreen).toHaveCount(0);
  await expect(atlas.getByRole("button", { name: "Fullscreen graph" })).toBeFocused();
  await inspector.getByRole("button", { name: "Evidence inspector" }).click();
  await expect(inspector.getByRole("button", { name: "Evidence inspector" })).toHaveAttribute("aria-expanded", "false");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("bounds a large repository map and searches assets beyond the current module window", async ({ page, isMobile }, info) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const atlas = await upload(page, 650);
  await atlas.getByRole("button", { name: "2D map view" }).click();
  const graph = atlas.getByRole("region", { name: "Dependency graph", exact: true });
  await expect(graph.locator(".atlas-node")).toHaveCount(5);
  expect(await page.locator("canvas").count()).toBe(0);
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("large-repository.png") });
  await atlas.getByRole("list", { name: "Map nodes" }).getByRole("button", { name: /^units\// }).click();
  await expect(graph.getByRole("button", { name: /units\.item_\d+, Module/ })).toHaveCount(7);
  const elapsed = await graph.evaluate(async (surface) => {
    const firstModule = surface.querySelector(".atlas-node strong")?.textContent;
    const start = performance.now();
    const button = document.querySelector<HTMLButtonElement>('nav[aria-label="Map pages"] button[aria-label="Next page"]');
    button?.click();
    await new Promise<void>((resolve) => {
      const observer = new MutationObserver(() => {
        if (firstModule && !surface.textContent?.includes(firstModule)) { observer.disconnect(); resolve(); }
      });
      observer.observe(surface, { subtree: true, childList: true, characterData: true });
      if (firstModule && !surface.textContent?.includes(firstModule)) { observer.disconnect(); resolve(); }
    });
    return performance.now() - start;
  });
  await info.attach("page-latency", { body: JSON.stringify({ elapsed }), contentType: "application/json" });
  expect(elapsed).toBeLessThan(1200);
  await expect(atlas.getByRole("navigation", { name: "Map pages" })).toContainText("2 /");
  await atlas.getByRole("searchbox").fill("zz_probe.py");
  await atlas.getByRole("combobox", { name: "Filter by node type" }).selectOption("source_file");
  await atlas.getByRole("list", { name: "Matching nodes" }).getByRole("button", { name: "zz_probe.py Source file" }).click();
  await expect(atlas.getByRole("complementary", { name: "Evidence inspector" }).getByRole("heading", { name: "zz_probe.py", exact: true })).toBeVisible();
  await atlas.getByRole("navigation", { name: "Exploration level" }).getByRole("button", { name: "Repository" }).click();
  await atlas.getByRole("combobox", { name: "Filter by node type" }).selectOption("");
  await atlas.getByRole("button", { name: "3D map view" }).click();
  const network = atlas.locator(".atlas-spatial");
  await expect(network).toHaveAttribute("data-spatial-nodes", isMobile ? "160" : "360");
  await expect(atlas.getByRole("navigation", { name: "Network pages" })).toBeVisible();
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("large-network.png") });
  await atlas.getByRole("searchbox").fill("math");
  await atlas.getByRole("list", { name: "Matching nodes" }).getByRole("button", { name: /^math Library$/i }).click();
  await expect(atlas.getByRole("complementary", { name: "Evidence inspector" }).getByRole("heading", { name: "math", exact: true })).toBeVisible();
  await expect(network).toHaveAttribute("data-spatial-nodes", isMobile ? "160" : "360");
  expect(Number(await network.getAttribute("data-spatial-routes"))).toBeGreaterThan(100);
  await expect(network.locator(".atlas-spatial-label[data-emphasis=true]")).toHaveText("math");
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await network.screenshot({ path: info.outputPath("large-selected-network.png") });
});

test("shares selection, direction and source evidence across the genuine 3D and 2D maps", async ({ page, isMobile }, info) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    const gl = WebGL2RenderingContext.prototype;
    const { getUniformLocation, uniformMatrix4fv, drawArrays } = gl;
    const modelViewLocations = new WeakSet<WebGLUniformLocation>();
    gl.getUniformLocation = function (program, name) {
      const location = getUniformLocation.call(this, program, name);
      if (location && name === "modelViewMatrix") modelViewLocations.add(location);
      return location;
    };
    gl.uniformMatrix4fv = function (location, transpose, data, offset, length) {
      if (location && modelViewLocations.has(location)
        && this.canvas instanceof HTMLCanvasElement && "atlasSpaceCanvas" in this.canvas.dataset) {
        this.canvas.dataset.testPose = Array.from(data).join(",");
      }
      uniformMatrix4fv.call(this, location, transpose, data, offset, length);
    };
    gl.drawArrays = function (mode, first, count) {
      if (this.canvas instanceof HTMLCanvasElement && "atlasSpaceCanvas" in this.canvas.dataset) {
        this.canvas.dataset.testFrames = String(Number(this.canvas.dataset.testFrames ?? 0) + 1);
      }
      drawArrays.call(this, mode, first, count);
    };
  });
  const response = page.waitForResponse((result) => /\/api\/v1\/scans\/[a-f\d-]+\/graph$/.test(result.url()) && result.ok());
  const atlas = await upload(page);
  const report = await page.request.get((await response).url());
  expect(report.ok()).toBe(true);
  const graph = await report.json() as Graph;
  await atlas.getByRole("button", { name: "3D map view" }).click();
  const space = atlas.locator(".atlas-spatial");
  const canvas = space.locator("canvas[data-atlas-space-canvas]");
  await expect(canvas).toBeVisible();
  expect(graph.nodes.some((node) => node.type === "risk_assessment")).toBe(true);
  expect(graph.edges.some((edge) => edge.type === "assessed_by")).toBe(true);
  const projected = projectGraph(graph);
  await expect(space).toHaveAttribute("data-spatial-nodes", String(projected.nodes.length));
  await expect(atlas.locator(".atlas-footer").getByRole("status")).toContainText(`${projected.nodes.length} individual nodes`);
  await expect(space).toHaveAttribute("data-spatial-routes", String(projected.edges.length));
  await expect(atlas.getByRole("combobox", { name: "Filter by node type" }).getByRole("option", { name: "Risk assessment" })).toHaveCount(0);
  const pose = () => canvas.getAttribute("data-test-pose");
  const frameCount = () => canvas.getAttribute("data-test-frames");
  const nextFrames = () => canvas.evaluate(() => new Promise<void>((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  }));
  await canvas.scrollIntoViewIfNeeded();
  await expect.poll(frameCount).toMatch(/^[1-9]\d*$/);
  const initialPose = await pose();
  const initialFrames = await frameCount();
  await nextFrames();
  expect(await frameCount()).toBe(initialFrames);
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("spatial-repository.png") });
  if (!isMobile) {
    const bounds = (await canvas.boundingBox())!;
    await page.mouse.move(bounds.x + bounds.width * .52, bounds.y + bounds.height * .47);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width * .65, bounds.y + bounds.height * .56, { steps: 12 });
    await page.mouse.up();
    await expect.poll(pose).not.toBe(initialPose);
    const orbited = await pose();
    await page.mouse.wheel(0, -190);
    await expect.poll(pose).not.toBe(orbited);
    const zoomed = await pose();
    await page.mouse.down({ button: "right" });
    await page.mouse.move(bounds.x + bounds.width * .59, bounds.y + bounds.height * .52, { steps: 7 });
    await page.mouse.up({ button: "right" });
    await expect.poll(pose).not.toBe(zoomed);
    await atlas.getByRole("button", { name: "Fit 3D map" }).click();
  }

  await atlas.getByRole("searchbox").fill("md5");
  await atlas.getByRole("list", { name: "Matching nodes" }).getByRole("button", { name: "MD5 Algorithm", exact: true }).click();
  const evidence = atlas.getByRole("complementary", { name: "Evidence inspector" });
  await expect(evidence.getByRole("heading", { name: "MD5", exact: true })).toBeVisible();
  await expect(space).toHaveAttribute("data-spatial-nodes", String(projected.nodes.length));
  await expect(space).toHaveAttribute("data-spatial-routes", String(projected.edges.length));
  await expect(space.locator(".atlas-spatial-label[data-emphasis=true]")).toContainText("MD5");
  await atlas.getByRole("navigation", { name: "Exploration level" }).getByRole("button", { name: "Asset" }).click();
  const direction = atlas.getByRole("combobox", { name: "Relationship direction" });
  const filter = atlas.getByRole("combobox", { name: "Filter by node type" });
  await filter.selectOption("operation");
  await expect(evidence.getByRole("heading", { name: "MD5", exact: true })).toBeVisible();
  await direction.selectOption("outgoing");
  await expect(space).toHaveAttribute("data-spatial-routes", "0");
  await direction.selectOption("incoming");
  await expect(space).toHaveAttribute("data-spatial-routes", "1");
  await atlas.getByRole("button", { name: "Isolate neighbourhood" }).click();
  await expect(space).toHaveAttribute("data-spatial-nodes", "2");
  await evidence.getByText("Source evidence", { exact: true }).first().click();
  await expect(evidence.locator(".inspector-relationships").getByText("core.py:2:1", { exact: true }).first()).toBeVisible();
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.waitForTimeout(590);
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("spatial-asset.png") });

  await atlas.getByRole("button", { name: "2D map view" }).click();
  await expect(canvas).toBeHidden();
  const hiddenFrames = await frameCount();
  await nextFrames();
  expect(await frameCount()).toBe(hiddenFrames);
  await expect(direction).toHaveValue("incoming");
  await expect(filter).toHaveValue("operation");
  await expect(atlas.getByRole("button", { name: "Restore context" })).toHaveAttribute("aria-pressed", "true");
  await expect(evidence.locator(".inspector-relationships").getByText("core.py:2:1", { exact: true }).first()).toBeVisible();
  await expect(atlas.locator(".atlas-node[data-selected=true]")).toContainText("MD5");
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.waitForTimeout(450);
  if (process.env.QYPHRA_ATLAS_RECORD === "1") await page.screenshot({ path: info.outputPath("directional-asset.png") });

  await atlas.getByRole("button", { name: "3D map view" }).click();
  await expect(canvas).toBeVisible();
  await expect(canvas).toHaveCount(1);
  await expect(space).toHaveAttribute("data-spatial-routes", "1");
  await expect(evidence.locator(".inspector-relationships").getByText("core.py:2:1", { exact: true }).first()).toBeVisible();
  if (!isMobile) {
    const widthWithInspector = (await canvas.boundingBox())!.width;
    await evidence.getByRole("button", { name: "Evidence inspector" }).click();
    await expect.poll(async () => (await canvas.boundingBox())!.width).toBeGreaterThan(widthWithInspector + 100);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("keeps the approved 2D graph available without WebGL 2", async ({ page }) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, type: string, ...args: unknown[]) {
      return type === "webgl2" ? null : Reflect.apply(original, this, [type, ...args]);
    } as typeof original;
  });
  const atlas = await upload(page);
  await atlas.getByRole("button", { name: "3D map view" }).click();
  await expect(atlas.getByText("3D requires WebGL 2. The 2D map and evidence remain available.")).toBeVisible();
  await expect(atlas.getByRole("button", { name: "2D map view" })).toHaveAttribute("aria-pressed", "true");
  await expect(atlas.locator(".atlas-node")).toHaveCount(4);
});
