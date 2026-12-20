import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { randomUUID } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { signInFixture } from "./auth-fixture";

const root = fileURLToPath(new URL("../../", import.meta.url));

test.beforeEach(async ({ page }, info) => {
  if (!info.title.startsWith("opens the read-only sample")) await signInFixture(page);
});

function zip(mode: "complete" | "partial" | "non-crypto" | "guidance" | "weak-crypto" = "complete"): Buffer {
  return execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
stream = io.BytesIO()
with zipfile.ZipFile(stream, "w") as archive:
    archive.writestr("unrelated.tsx", "export const App = () => <div />;")
    if sys.argv[1] == "guidance":
        archive.writestr("tests/guidance.py", """import ssl
from cryptography.hazmat.primitives.asymmetric import rsa
context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
context.minimum_version = ssl.TLSVersion.TLSv1
context.maximum_version = ssl.TLSVersion.TLSv1_1
ssl.SSLContext(ssl.PROTOCOL_TLSv1)
rsa.generate_private_key(public_exponent=65537, key_size=1537)
""")
    elif sys.argv[1] == "weak-crypto":
        archive.writestr("src/cipher.js", """const crypto = require('crypto');
crypto.createCipheriv('des', key, iv);
""")
        archive.writestr("tests/digest.js", """const crypto = require('crypto');
crypto.createHash('md5').update('fixture_secret_canary');
""")
    elif sys.argv[1] != "non-crypto":
        archive.writestr("core.py", "import hashlib\\nhashlib.md5(b'fixture')\\nhashlib.sha256(b'fixture')\\n")
        archive.writestr("consumer.py", "import core\\n")
    if sys.argv[1] == "partial":
        archive.writestr("broken.py", "import @")
        archive.writestr("package.json", '{"dependencies":null}')
sys.stdout.buffer.write(stream.getvalue())
`, mode], { cwd: root });
}

async function submit(page: Page, data: Buffer) {
  await expect(page.getByRole("button", { name: "Upload and scan" })).toBeEnabled();
  await page.getByLabel("Repository ZIP").setInputFiles({
    name: "repository.zip", mimeType: "application/zip", buffer: data,
  });
  await page.getByRole("button", { name: "Upload and scan" }).click();
  await expect(page).toHaveURL(/\/workspace\/scans\/[a-f\d-]{36}$/);
}

test("uses server upload limits and accepts a ZIP larger than the old cap", async ({ page }, testInfo) => {
  const fixtureDir = testInfo.outputPath("upload-fixtures");
  mkdirSync(fixtureDir, { recursive: true });
  try {
    execFileSync("uv", ["run", "--locked", "python", "-c", `
import pathlib, sys, zipfile
root = pathlib.Path(sys.argv[1])
with (root / "too-large.zip").open("wb") as rejected:
    rejected.truncate(25 * 1024 * 1024)
with zipfile.ZipFile(root / "repository.zip", "w") as archive:
    archive.writestr("app.py", "import hashlib\\nhashlib.md5(b'fixture')\\n")
    for part in range(3):
        with archive.open(f"data/{part}.bin", "w") as member:
            for _ in range(7):
                member.write(bytes(1024 * 1024))
`, fixtureDir], { cwd: root });

    let uploadRequests = 0;
    page.on("request", (request) => {
      if (request.method() === "POST" && new URL(request.url()).pathname === "/api/v1/scans") uploadRequests++;
    });
    await page.goto("/workspace/new");
    await expect(page.getByRole("button", { name: "Upload and scan" })).toBeEnabled();
    await expect(page.getByText(/up to .* per ZIP/i)).toHaveCount(0);
    await page.getByLabel("Repository ZIP").setInputFiles(`${fixtureDir}/too-large.zip`);
    await page.getByRole("button", { name: "Upload and scan" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "exceeds the 24 MiB upload limit" })).toBeVisible();
    expect(uploadRequests).toBe(0);

    await page.getByLabel("Repository ZIP").setInputFiles(`${fixtureDir}/repository.zip`);
    await page.getByRole("button", { name: "Upload and scan" }).click();
    await expect(page).toHaveURL(/\/workspace\/scans\/[a-f\d-]{36}$/);
    await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
    expect(uploadRequests).toBe(1);
  } finally {
    rmSync(fixtureDir, { recursive: true, force: true });
  }
});

test("shows transfer progress and recovers from an upload rejected by the API", async ({ page }) => {
  await page.goto("/workspace/new");
  await expect(page.getByRole("button", { name: "Upload and scan" })).toBeEnabled();
  await page.evaluate(() => {
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (body) {
      XMLHttpRequest.prototype.send = send;
      send.call(this, body);
      // Intercepted requests do not produce native transfer events in Chromium.
      this.upload.dispatchEvent(new ProgressEvent("progress", { lengthComputable: true, loaded: 37, total: 100 }));
    };
  });
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/v1/scans", async (route) => {
    await gate;
    await route.fulfill({ status: 413, json: { error: { code: "upload_too_large", message: "Remove generated files or split the repository." } } });
  }, { times: 1 });
  try {
    await page.getByLabel("Repository ZIP").setInputFiles({
      name: "repository.zip", mimeType: "application/zip", buffer: zip(),
    });
    await page.getByRole("button", { name: "Upload and scan" }).click();
    const progress = page.getByRole("progressbar", { name: "ZIP upload progress" });
    await expect(progress).toBeVisible();
    await expect(progress).toHaveAttribute("aria-valuenow", "37");
    await expect(page.getByText("37%", { exact: true })).toBeVisible();
    await expect(progress.locator(".upload-progress-fill")).toHaveCSS("scale", "0.37 1");
    await expect(page.getByText("Uploading repository...", { exact: true })).toBeVisible();
    await expect(page.locator("progress")).toHaveCount(0);
    await expect(page.locator(".scan-processing")).toHaveCount(0);
  } finally {
    release();
  }
  await expect(page.getByRole("alert").filter({ hasText: "Remove generated files or split the repository." })).toBeVisible();
  await submit(page, zip());
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
});

async function assertViewport(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}

test("opens the read-only sample from the landing page and can start a real scan", async ({ page, isMobile }) => {
  if (isMobile) await page.setViewportSize({ width: 320, height: 720 });
  const blockedApi = "**/api/v1/**";
  let apiRequests = 0;
  await page.route(blockedApi, (route) => {
    apiRequests++;
    return route.abort();
  });
  await page.goto("/");
  const tagline = page.locator('[data-slide="core"]').getByText("Discover. Assess. Evolve.", { exact: true });
  const promise = page.getByText("The quantum era awaits.", { exact: true });
  const startLink = page.getByRole("link", { name: "Start a scan" });
  const sampleLink = page.getByRole("link", { name: "Explore sample" });
  await expect(tagline).toBeVisible();
  await expect(promise).toBeInViewport();
  await expect(startLink).toBeInViewport();
  await expect(sampleLink).toBeInViewport();
  await expect(sampleLink).toHaveCSS("border-top-width", "1px");
  expect((await tagline.boundingBox())!.y).toBeLessThan((await promise.boundingBox())!.y);
  expect((await promise.boundingBox())!.y).toBeLessThan((await sampleLink.boundingBox())!.y);
  await assertViewport(page);
  if (isMobile) await sampleLink.tap();
  else {
    await startLink.focus();
    await page.keyboard.press("Tab");
    await expect(sampleLink).toBeFocused();
    await expect(sampleLink).toHaveCSS("outline-style", "solid");
    await page.keyboard.press("Enter");
  }
  await expect(page).toHaveURL(/\/workspace\/sample$/);

  const list = page.getByRole("list", { name: "Findings" });
  const tls = list.getByRole("button", { name: /TLS minimum version/ });
  const rsa = list.getByRole("button", { name: /RSA key generation/ });
  const panel = isMobile ? page.getByRole("dialog", { name: "Read-only sample audit" }) :
    page.getByRole("complementary", { name: "Finding details" });
  if (!isMobile) await expect(tls).toHaveAttribute("aria-current", "true");
  await expect(panel.getByRole("heading", { name: /Raise the minimum/ })).toBeVisible();
  await expect(panel.getByText("Negotiated protocol")).toBeVisible();
  await expect(panel.getByText("Unknown", { exact: true })).toBeVisible();
  const excerpt = panel.getByText("RFC 9325 §3.1.1 · View excerpt", { exact: true });
  if (isMobile) await excerpt.tap();
  else await excerpt.press("Enter");
  await expect(panel.locator("blockquote")).toContainText("MUST NOT negotiate TLS version 1.0");
  await panel.getByText("Citation details", { exact: true }).click();
  await expect(panel.getByText("Source SHA-256")).toBeVisible();
  if (isMobile) {
    await page.keyboard.press("Escape");
    await expect(tls).toBeFocused();
    await expect(tls).toHaveAttribute("aria-current", "true");
    await rsa.tap();
  } else await rsa.press("Enter");

  await expect(panel.getByRole("heading", { name: /modulus length in bits/ })).toBeVisible();
  await expect(panel.getByText("Manual review", { exact: true })).toBeVisible();
  await panel.getByText("Source evidence", { exact: true }).click();
  await expect(panel.getByText("Source excerpt omitted by the local API.")).toBeVisible();
  await expect(page.locator("main")).not.toContainText("1537");
  expect(readFileSync(resolve(root, "frontend/src/app/workspace/sample/audit-data.ts"), "utf8")).not.toContain("1537");
  if (isMobile) await panel.getByRole("button", { name: "Close guidance" }).tap();
  await expect(rsa).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("heading", { name: "Sample audit", exact: true })).toBeVisible();
  await expect(page.getByText("Read-only findings from a fixture repository.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Download CBOM" })).toHaveCount(0);
  await assertViewport(page);
  expect(apiRequests).toBe(0);

  await page.unroute(blockedApi);
  await page.getByRole("link", { name: "Start a real scan" }).click();
  await expect(page).toHaveURL(/\/login\?next=%2Fworkspace%2Fnew$/);
  await expect(page.getByRole("heading", { name: "Welcome back." })).toBeVisible();
  await signInFixture(page);
  await page.reload();
  await submit(page, zip());
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
});

test("findings guidance matches the CLI using the cached corpus", async ({ page, isMobile }, testInfo) => {
  const corpus = resolve(root, process.env.QYPHRA_API_CORPUS_DIRECTORY ?? ".qyphra-corpus");
  test.skip(!existsSync(resolve(corpus, "retrieval-v1.npz")), "Requires a built local corpus index");
  if (isMobile) await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/workspace/new");
  await submit(page, zip("guidance"));
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  const findingsResponse = page.waitForResponse((response) =>
    /^\/api\/v1\/scans\/[a-f\d-]+\/findings$/.test(new URL(response.url()).pathname) && response.ok());
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Findings" }).click();
  const saved = await (await findingsResponse).text();
  expect(saved).not.toContain("1537");
  const reportPath = testInfo.outputPath("findings.json");
  mkdirSync(testInfo.outputDir, { recursive: true });
  writeFileSync(reportPath, saved);
  const cli = JSON.parse(execFileSync("uv", [
    "run", "--locked", "qyphra", "corpus", "--directory", corpus, "guidance", reportPath,
  ], { cwd: root, encoding: "utf8" }));
  expect(cli.findings).toHaveLength(4);

  const isGuidance = (url: string) => new URL(url).pathname.endsWith("/guidance");
  const list = page.getByRole("list", { name: "Findings" });
  const desktopPane = page.getByRole("complementary", { name: "Finding details" });
  const mobilePane = page.getByRole("dialog", { name: "Standards guidance" });
  const panel = isMobile ? mobilePane : desktopPane;
  if (!isMobile) {
    await expect(panel).toContainText("Select a finding");
    await expect(panel).toHaveCSS("position", "sticky");
    await expect(panel).toHaveCSS("overflow-y", "auto");
    expect(await list.evaluate((element) => element.getBoundingClientRect().right))
      .toBeLessThan(await panel.evaluate((element) => element.getBoundingClientRect().left));
  }
  await page.route("**/findings/*/guidance", (route) => route.abort("failed"), { times: 1 });
  for (const item of cli.findings) {
    const row = list.locator(`[data-finding-id="${item.finding_id}"]`);
    const trigger = row.getByRole("button");
    await expect(row.getByText("Test / fixture")).toBeVisible();
    const rowHeight = await row.evaluate((element) => element.getBoundingClientRect().height);
    const close = mobilePane.getByRole("button", { name: "Close guidance" });
    const response = page.waitForResponse((reply) => isGuidance(reply.url()) && reply.ok());
    if (isMobile) await trigger.tap();
    else {
      await trigger.focus();
      await page.keyboard.press("Enter");
      await expect(trigger).toBeFocused();
      await expect(trigger).toHaveAttribute("aria-current", "true");
      await expect(list.locator('[aria-current="true"]')).toHaveCount(1);
      await expect(trigger).toHaveCSS("border-inline-start-width", "2px");
      await expect(trigger).toHaveCSS("border-inline-start-color", "rgb(155, 216, 191)");
    }
    if (item === cli.findings[0]) {
      await expect(panel.getByRole("alert")).toContainText("Could not load guidance");
      await panel.getByRole("button", { name: "Retry guidance" }).click();
    }
    const payload = await (await response).text();
    expect(payload).not.toContain("1537");
    expect(JSON.parse(payload)).toEqual(item);
    const guidance = panel.getByRole("region", { name: "Guidance result" });
    await expect(guidance.getByRole("heading").first()).toHaveText(item.action);
    await expect(guidance.getByText(`${item.file}:${item.line}`, { exact: true })).toBeVisible();
    await expect(guidance.getByRole("heading", { name: "What remains unknown" })).toBeVisible();
    if (item.observation.algorithm === "TLS") {
      await expect(guidance).toContainText("Obsolete TLS setting");
      await expect(guidance).toContainText("Recommendation");
      await expect(guidance).toContainText(item.observation.configured_version);
      await expect(guidance).toContainText(item.observation.setting_kind);
      await expect(guidance.getByText("Negotiated protocol")).toBeVisible();
      await expect(guidance.getByText("Unknown", { exact: true })).toBeVisible();
      const excerpt = guidance.getByText("RFC 9325 §3.1.1 · View excerpt", { exact: true });
      await expect(guidance.getByText(item.evidence[0].supports[0].statement, { exact: true })).toBeVisible();
      const quote = guidance.locator("blockquote");
      await expect(quote).toBeHidden();
      if (isMobile) await excerpt.tap();
      else {
        await excerpt.press("Enter");
      }
      await expect(quote).toBeVisible();
      expect(await quote.evaluate((element) => element.textContent)).toBe(item.evidence[0].excerpt);
      const hash = guidance.getByText(item.evidence[0].sha256, { exact: true });
      await expect(hash).toBeHidden();
      const citationDetails = guidance.getByText("Citation details", { exact: true });
      if (isMobile) await citationDetails.tap();
      else {
        await page.keyboard.press("Tab");
        await expect(citationDetails).toBeFocused();
        await page.keyboard.press("Space");
      }
      await expect(hash).toBeVisible();
      await expect(guidance.getByText("Revision", { exact: true })).toBeVisible();
      await expect(guidance.getByRole("link")).toHaveAttribute(
        "href", "https://www.rfc-editor.org/rfc/rfc9325.html#section-3.1.1",
      );
      for (const element of [panel, quote, hash]) {
        expect(await element.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
      }
    } else {
      await expect(guidance).toContainText("Manual review");
      await expect(guidance.getByText("RSA size is unknown", { exact: true })).toBeVisible();
      await expect(guidance).toContainText("modulus length in bits");
      await expect(guidance.getByText("5 p. 25 · View excerpt", { exact: true })).toBeVisible();
      await panel.getByText("Source evidence", { exact: true }).click();
      const source = panel.getByText("key_generation(RSA, [redacted])", { exact: true });
      await expect(source).toBeVisible();
      await expect(source.locator(".source-operation")).toHaveText("key_generation");
      expect(await source.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
    }
    await expect(panel).not.toContainText("1537");
    if (isMobile) {
      if (item === cli.findings[0]) await page.keyboard.press("Escape");
      else await close.tap();
      await expect(panel).toBeHidden();
      await expect(trigger).toBeFocused();
    } else {
      await expect(mobilePane).toBeHidden();
    }
    expect(await row.evaluate((element) => element.getBoundingClientRect().height)).toBe(rowHeight);
  }
  await assertViewport(page);
});

test("missing standards corpus leaves findings available", async ({ page, isMobile }) => {
  test.skip(process.env.QYPHRA_TEST_CORPUS_UNAVAILABLE !== "1", "Requires an unavailable corpus");
  await page.goto("/workspace/new");
  await submit(page, zip("guidance"));
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Findings" }).click();
  const list = page.getByRole("list", { name: "Findings" });
  const row = list.getByRole("button", { name: /minimum version/ });
  const unavailable = page.waitForResponse((response) =>
    new URL(response.url()).pathname.endsWith("/guidance") && response.status() === 503);
  await row.click();
  expect((await (await unavailable).json()).error.code).toBe("corpus_unavailable");
  const panel = isMobile ? page.getByRole("dialog", { name: "Standards guidance" }) :
    page.getByRole("complementary", { name: "Finding details" });
  await expect(panel.getByRole("alert")).toContainText("Standards corpus unavailable");
  await expect(panel.getByRole("button", { name: "Retry guidance" })).toBeEnabled();
  if (isMobile) await panel.getByRole("button", { name: "Close guidance" }).click();
  await expect(list).toBeVisible();
  await assertViewport(page);
});

test("weak-crypto findings distinguish scanner severity from guidance", async ({ page, isMobile }) => {
  const corpus = resolve(root, process.env.QYPHRA_API_CORPUS_DIRECTORY ?? ".qyphra-corpus");
  const manifest = resolve(corpus, "manifest.json");
  test.skip(!existsSync(resolve(corpus, "retrieval-v1.npz")) || !existsSync(manifest) ||
    !JSON.parse(readFileSync(manifest, "utf8")).documents["rfc-4772"],
  "Requires the updated local corpus");
  if (isMobile) await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/workspace/new");
  await submit(page, zip("weak-crypto"));
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Findings" }).click();
  const list = page.getByRole("list", { name: "Findings" });
  const des = list.getByRole("button", { name: /DES encrypt/ });
  const md5 = list.getByRole("button", { name: /MD5 hash/ });
  const panel = isMobile ? page.getByRole("dialog", { name: "Standards guidance" }) :
    page.getByRole("complementary", { name: "Finding details" });
  await expect(des.getByText("Test / fixture")).toHaveCount(0);
  await expect(md5.getByText("Test / fixture")).toBeVisible();
  await des.click();
  await expect(panel.getByRole("heading", { name: /Replace single DES for new encryption/ })).toBeVisible();
  await expect(panel.getByText("RFC 4772 §9 · View excerpt", { exact: true })).toBeVisible();
  if (isMobile) await page.keyboard.press("Escape");
  await md5.click();
  await expect(panel.getByText("Manual review", { exact: true })).toBeVisible();
  await expect(panel).toContainText(/Scanner severity\s+critical/i);
  await expect(panel.getByText("RFC 6151 §2 · View excerpt", { exact: true })).toBeVisible();
  await panel.getByText("Source evidence", { exact: true }).click();
  await expect(panel.getByText("hashing(MD5, [redacted])", { exact: true })).toBeVisible();
  await expect(panel).not.toContainText("fixture_secret_canary");
  await assertViewport(page);
});

test("upload, visit each report, and download the backend CBOM", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Qyphra");
  await assertViewport(page);
  if (process.env.QYPHRA_RECORD === "1") await page.screenshot({ path: testInfo.outputPath("landing.png") });
  await page.getByRole("link", { name: "Start a scan" }).click();
  await page.getByRole("button", { name: "Upload and scan" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Choose a non-empty ZIP archive." })).toBeVisible();
  await submit(page, zip());
  await expect(page.getByRole("heading", { name: "Scan overview" })).toBeVisible();
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();

  const overview = page.url();
  const nav = page.getByRole("navigation", { name: "Scan reports" });
  await nav.getByRole("link", { name: "Findings" }).click();
  await expect(page.getByRole("list", { name: "Findings" }).getByText("MD5", { exact: true })).toBeVisible();
  await expect(page.getByRole("list", { name: "Findings" }).getByText("core.py:2:1")).toBeVisible();
  await page.getByLabel("Filter findings").fill("missing-algorithm");
  await expect(page.getByRole("heading", { name: "No matching findings" })).toBeVisible();
  await page.getByLabel("Filter findings").clear();
  await assertViewport(page);
  if (process.env.QYPHRA_RECORD === "1") await page.screenshot({ path: testInfo.outputPath("findings.png") });

  await nav.getByRole("link", { name: "Assessment" }).click();
  await expect(page.getByRole("heading", { name: "Migration urgency" })).toBeVisible();
  await page.getByText("MD5 · hashing", { exact: true }).click();
  await expect(page.getByText("Alternatives · SHA-256, SHA3-256")).toBeVisible();

  await nav.getByRole("link", { name: "Dependency explorer" }).click();
  await page.getByText("All source relationships", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Dependency relationships" })).toContainText("imports");
  await expect(page.getByRole("region", { name: "Dependency graph", exact: true })).toBeVisible();
  await assertViewport(page);

  await nav.getByRole("link", { name: "Migration plan" }).click();
  const plan = page.getByRole("region", { name: "Dependency-ordered migration candidates" });
  await expect(plan.getByRole("heading", { name: "core" })).toBeVisible();
  await expect(plan.getByText("MD5 · hashing", { exact: true })).toBeVisible();
  await expect(plan.getByText("SHA-256 · hashing", { exact: true })).toHaveCount(0);
  await expect(plan.getByRole("heading", { name: /unrelated/ })).toHaveCount(0);
  await expect(plan.getByRole("heading", { name: "consumer" })).toHaveCount(0);
  await plan.getByText("Structural context", { exact: true }).click();
  await expect(plan.getByText("Direct consumers · consumer")).toBeVisible();
  await expect(plan.getByText(/consumer → core · confirmed/)).toBeVisible();
  await page.getByText("Monitor (1)", { exact: true }).click();
  await expect(page.getByText("SHA-256 · hashing", { exact: true })).toBeVisible();
  await page.getByText("Complete structural ordering (3 components)").click();
  await expect(page.getByRole("heading", { name: "consumer" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /unrelated/ })).toBeVisible();
  await expect(page.getByText(/After component \d+/)).toBeVisible();

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download CBOM" }).click();
  expect((await downloading).suggestedFilename()).toMatch(/\.cbom\.json$/);
  await page.getByRole("navigation", { name: "Workspace navigation" }).getByRole("link", { name: "Repository scans" }).click();
  await expect(page.getByRole("link", { name: new RegExp(new URL(overview).pathname.split("/").at(-1)!) })).toBeVisible();
  expect(errors).toEqual([]);
});

test("labels certificate roles and groups PEM and DER occurrences in one migration item", async ({ page }) => {
  const archive = execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
from datetime import UTC, datetime, timedelta
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
subject = rsa.generate_private_key(public_exponent=65537, key_size=1024)
issuer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
start = datetime(2025, 1, 1, tzinfo=UTC)
cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Subject")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Issuer")]))
        .public_key(subject.public_key()).serial_number(1).not_valid_before(start)
        .not_valid_after(start + timedelta(days=1))
        .sign(issuer, hashes.SHA256(), rsa_padding=padding.PSS(mgf=padding.MGF1(hashes.SHA384()), salt_length=20)))
stream = io.BytesIO()
with zipfile.ZipFile(stream, "w") as archive:
    archive.writestr("ca.pem", cert.public_bytes(serialization.Encoding.PEM))
    archive.writestr("ca.der", cert.public_bytes(serialization.Encoding.DER))
sys.stdout.buffer.write(stream.getvalue())
`], { cwd: root });
  await page.goto("/workspace/new");
  await submit(page, archive);
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  const navigation = page.getByRole("navigation", { name: "Scan reports" });
  await navigation.getByRole("link", { name: "Assessment" }).click();
  const report = page.getByRole("region", { name: "Assessment report" });
  const issuer = report.locator("details").filter({ hasText: "Issuer signature · RSA" }).first();
  await issuer.locator("summary").click();
  await expect(issuer.getByLabel("Certificate parameters")).toContainText("SHA-384");
  await expect(issuer.getByText("Issuer key parameters are unavailable", { exact: false })).toBeVisible();
  await expect(issuer.getByText(/operation or direction is unresolved/)).toHaveCount(0);
  const subject = report.locator("details").filter({ hasText: "Subject public key · RSA" }).first();
  await subject.locator("summary").click();
  await expect(subject.getByLabel("Certificate parameters")).toContainText("1024 bits");
  await expect(subject.getByText("Rotate or retire the undersized certificate subject key.")).toBeVisible();

  await navigation.getByRole("link", { name: "Migration plan" }).click();
  await expect(page.getByText("Migration candidates", { exact: true }).locator("..").locator("dd")).toHaveText("1");
  const work = page.getByRole("region", { name: "Certificate work items" });
  const cards = work.locator(":scope > ul > li > details");
  await expect(cards).toHaveCount(1);
  await cards.locator(":scope > summary").click();
  await expect(work.getByRole("region", { name: "Issuer signature · RSA" })).toBeVisible();
  const action = work.getByRole("region", { name: "Subject public key · RSA" });
  await action.getByText("Occurrence evidence (2)").click();
  const occurrences = action.getByText("Occurrence evidence (2)").locator("..").getByRole("list");
  await expect(occurrences.getByText("ca.pem:1:1", { exact: true })).toBeVisible();
  await expect(occurrences.getByText("ca.der:1:1", { exact: true })).toBeVisible();
  await assertViewport(page);
});

test("partial reports, failed archives, and unknown scan IDs", async ({ page }) => {
  await page.goto("/workspace/new");
  await submit(page, zip("partial"));
  await expect(page.getByRole("heading", { name: "Partial results" })).toBeVisible();
  await expect(page.getByText("This result could not be generated.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Download CBOM" })).toHaveCount(0);
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Findings" }).click();
  await expect(page.getByRole("list", { name: "Findings" }).getByText("MD5", { exact: true })).toBeVisible();
  await page.getByText("Input diagnostics (1)").click();
  await expect(page.getByText(/broken\.py: SyntaxError/)).toBeVisible();

  await page.goto("/workspace/new");
  await submit(page, Buffer.from("malformed ZIP"));
  await expect(page.getByRole("heading", { name: "Scan failed" })).toBeVisible();
  await expect(page.getByText("Recreate the ZIP using standard compression.", { exact: false })).toBeVisible();

  await page.goto("/workspace");
  await page.getByText("Open a scan by ID", { exact: true }).click();
  await page.getByRole("button", { name: "Open scan" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Enter the complete scan UUID." })).toBeVisible();
  await page.getByLabel("Scan ID").fill(randomUUID());
  await page.getByRole("button", { name: "Open scan" }).click();
  await expect(page.getByRole("heading", { name: "Scan unavailable" })).toBeVisible();
});

test("keeps report data scoped to the active scan and renders non-crypto empty states", async ({ page }) => {
  await page.goto("/workspace/new");
  await submit(page, zip());
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  const routes = page.getByRole("navigation", { name: "Scan reports" });
  await routes.getByRole("link", { name: "Findings" }).click();
  await expect(page.getByRole("list", { name: "Findings" }).getByText("MD5", { exact: true })).toBeVisible();
  const original = page.url();

  await page.getByRole("navigation", { name: "Workspace navigation" }).getByRole("link", { name: "New scan" }).click();
  await submit(page, zip("non-crypto"));
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  await routes.getByRole("link", { name: "Findings" }).click();
  await expect(page).not.toHaveURL(original);
  await expect(page.getByRole("heading", { name: "No cryptographic findings" })).toBeVisible();
  await expect(page.getByText("Standards guidance", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("list", { name: "Findings" }).getByText("MD5", { exact: true })).toHaveCount(0);
  await routes.getByRole("link", { name: "Assessment" }).click();
  await expect(page.getByRole("heading", { name: "No assessments" })).toBeVisible();
  await routes.getByRole("link", { name: "Migration plan" }).click();
  await expect(page.getByRole("heading", { name: "No migration candidates" })).toBeVisible();
  await expect(page.getByText(/Complete structural ordering \(1 component/)).toBeVisible();
  await assertViewport(page);
});
