import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import { fixtureBearer, signInFixture } from "./auth-fixture";

const api = "http://127.0.0.1:8300/api/v1";
const root = fileURLToPath(new URL("../../", import.meta.url));

test.beforeEach(async ({ page }) => signInFixture(page));

test("keeps the signed-in session when navigating between workspace pages", async ({ page }) => {
  await page.goto("/workspace");
  const navigation = page.getByRole("navigation", { name: "Workspace navigation" });
  await expect(navigation.getByRole("button", { name: "Sign out" })).toBeVisible();

  const restarts: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.resourceType() === "document" || path === "/api/auth/session") restarts.push(path);
  });

  for (let visit = 0; visit < 2; visit++) {
    await navigation.getByRole("link", { name: "New scan" }).click();
    await expect(page.getByRole("heading", { name: "New scan", exact: true })).toBeVisible();
    await navigation.getByRole("link", { name: "Repository scans" }).click();
    await expect(page.getByRole("heading", { name: "Dependency Explorer", exact: true })).toBeVisible();
  }

  expect(restarts).toEqual([]);
});

async function completeScan(request: APIRequestContext) {
  const archive = execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
buffer = io.BytesIO()
with zipfile.ZipFile(buffer, "w") as archive:
    archive.writestr("app.py", "import hashlib\\nhashlib.md5(b'audit')\\n")
sys.stdout.buffer.write(buffer.getvalue())
`], { cwd: root });
  const headers = { Authorization: await fixtureBearer(request) };
  const response = await request.post(`${api}/scans`, {
    data: archive, headers: { ...headers, "Content-Type": "application/zip" },
  });
  expect(response.status()).toBe(202);
  const { id } = await response.json();
  await expect.poll(async () => (await (await request.get(`${api}/scans/${id}`, { headers })).json()).state)
    .toBe("completed");
  return id as string;
}

function countRequests(page: Page, id: string) {
  const counts = { status: 0, findings: 0, assessment: 0, graph: 0 };
  page.on("request", (request) => {
    if (request.method() !== "GET") return;
    const path = new URL(request.url()).pathname;
    const base = `/api/v1/scans/${id}`;
    if (path === base) counts.status++;
    if (path === `${base}/findings`) counts.findings++;
    if (path === `${base}/assessment`) counts.assessment++;
    if (path === `${base}/graph`) counts.graph++;
  });
  return counts;
}

async function focusAndReconnect(page: Page) {
  await page.evaluate(async () => {
    const wait = () => new Promise((resolve) => setTimeout(resolve, 250));
    const original = Object.getOwnPropertyDescriptor(document, "visibilityState");
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
    await wait();
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    document.dispatchEvent(new Event("visibilitychange"));
    await wait();
    if (original) Object.defineProperty(document, "visibilityState", original);
    else Reflect.deleteProperty(document, "visibilityState");
    window.dispatchEvent(new Event("offline"));
    await wait();
    window.dispatchEvent(new Event("online"));
    await wait();
  });
}

test("reuses terminal scan reports through navigation, focus, reconnect, and idle history", async ({ page, request }) => {
  const id = await completeScan(request);
  await page.addInitScript((id) => sessionStorage.setItem("qyphra.recent-scans.v1:alice", id), id);
  const counts = countRequests(page, id);
  await page.goto(`/workspace/scans/${id}`);
  await expect(page.getByRole("heading", { name: "Report availability" })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Scan reports" });
  for (const [tab, heading] of [
    ["Findings", "Findings"], ["Assessment", "Assessment"],
    ["Dependency Explorer", "Dependency Explorer"], ["Migration plan", "Migration plan"],
    ["Findings", "Findings"], ["Assessment", "Assessment"], ["Dependency Explorer", "Dependency Explorer"],
  ]) {
    await nav.getByRole("link", { name: tab, exact: true }).click();
    await expect(page.getByRole("heading", { name: heading, exact: true, level: 1 })).toBeVisible();
    await expect(page.getByText("Loading report…")).toHaveCount(0);
    await page.waitForTimeout(200);
  }
  const navigation = { ...counts };
  await focusAndReconnect(page);
  const focused = { ...counts };
  await page.getByRole("link", { name: "Repository scans" }).click();
  await expect(page.getByRole("heading", { name: "Recent scans" })).toBeVisible();
  await page.waitForTimeout(2700);
  await focusAndReconnect(page);
  expect(navigation).toEqual({ status: 1, findings: 1, assessment: 1, graph: 1 });
  expect(focused).toEqual(navigation);
  expect(counts).toEqual(navigation);
});

test("removes a missing scan from history and suppresses further automatic requests", async ({ page }) => {
  const id = randomUUID();
  const counts = countRequests(page, id);
  await page.addInitScript((id) => {
    if (!sessionStorage.getItem("audit-seeded")) {
      sessionStorage.setItem("audit-seeded", "1");
      sessionStorage.setItem("qyphra.recent-scans.v1:alice", id);
    }
  }, id);
  await page.goto(`/workspace/scans/${id}`);
  await expect(page.getByRole("heading", { name: "Scan unavailable" })).toBeVisible();
  await expect(page.getByText("This scan is no longer available. Start a new scan to generate a fresh report.")).toBeVisible();
  await focusAndReconnect(page);
  await page.getByRole("link", { name: "Repository scans" }).click();
  await expect(page.getByText("No scans in this session.")).toBeVisible();
  await focusAndReconnect(page);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Scan unavailable" })).toBeVisible();
  await focusAndReconnect(page);
  expect(counts.status).toBe(1);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Scan unavailable" })).toBeVisible();
  expect(counts.status).toBe(1);
});

test("shares an in-flight report across remounts and fetches findings only on demand", async ({ page, request }) => {
  const id = await completeScan(request);
  const counts = countRequests(page, id);
  await page.goto(`/workspace/scans/${id}/dependencies`);
  await expect(page.getByRole("region", { name: "Dependency graph", exact: true })).toBeVisible();
  expect(counts.findings).toBe(0);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const findingUrl = `**/api/v1/scans/${id}/findings`;
  await page.route(findingUrl, async (route) => {
    await gate;
    await route.continue();
  });
  const nav = page.getByRole("navigation", { name: "Scan reports" });
  try {
    await nav.getByRole("link", { name: "Findings" }).click();
    await expect.poll(() => counts.findings).toBe(1);
    await nav.getByRole("link", { name: "Assessment" }).click();
    await expect(page.getByRole("heading", { name: "Migration urgency" })).toBeVisible();
    await nav.getByRole("link", { name: "Findings" }).click();
    await expect(page.getByText("Loading report…")).toBeVisible();
    expect(counts.findings).toBe(1);
  } finally {
    release();
  }
  await expect(page.getByRole("list", { name: "Findings" }).getByText("MD5", { exact: true })).toBeVisible();
  expect(counts.findings).toBe(1);
});

test("retires a cached completed scan when an uncached report confirms expiry", async ({ page, request }) => {
  const id = await completeScan(request);
  await page.addInitScript((id) => sessionStorage.setItem("qyphra.recent-scans.v1:alice", id), id);
  const counts = countRequests(page, id);
  await page.goto(`/workspace/scans/${id}`);
  await expect(page.getByRole("heading", { name: "Report availability" })).toBeVisible();
  await page.route(`**/api/v1/scans/${id}/findings`, (route) => route.fulfill({
    status: 404,
    json: { error: { code: "scan_not_found", message: "The scan does not exist or has expired." } },
  }));
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Findings" }).click();
  await expect(page.getByRole("heading", { name: "Scan unavailable" })).toBeVisible();
  await page.getByRole("link", { name: "Repository scans" }).click();
  await expect(page.getByText("No scans in this session.")).toBeVisible();
  expect(counts.status).toBe(1);
  expect(counts.findings).toBe(1);
});

test("recovers active polling after a transient failure and stops at a failed scan", async ({ page }) => {
  const id = randomUUID();
  const counts = countRequests(page, id);
  let failUntilRetry = true;
  await page.route(`**/api/v1/scans/${id}`, async (route) => {
    if (route.request().method() === "OPTIONS") return route.continue();
    if (counts.status > 2 && failUntilRetry) {
      await route.fulfill({ status: 503, json: { error: { code: "temporary", message: "Temporarily unavailable." } } });
      return;
    }
    await route.fulfill({ json: {
      id, state: failUntilRetry ? counts.status === 1 ? "queued" : "running" : "failed", created_at: "2025-01-01T00:00:00Z",
      available_results: [], diagnostics: [],
    } });
  });
  await page.goto(`/workspace/scans/${id}`);
  await expect(page.getByRole("heading", { name: "Scan queued" })).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Scan running" })).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Could not load scan" })).toBeVisible();
  failUntilRetry = false;
  await page.getByRole("button", { name: "Retry status" }).click();
  await expect(page.getByRole("heading", { name: "Scan failed" })).toBeVisible();
  const ended = counts.status;
  await page.waitForTimeout(2700);
  await focusAndReconnect(page);
  expect(counts.status).toBe(ended);
});
