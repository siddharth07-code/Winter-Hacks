import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { randomUUID } from "node:crypto";
import { mkdirSync, rmSync } from "node:fs";

const root = fileURLToPath(new URL("../../", import.meta.url));

function zip(mode: "complete" | "partial" | "non-crypto" = "complete"): Buffer {
  return execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
stream = io.BytesIO()
with zipfile.ZipFile(stream, "w") as archive:
    archive.writestr("unrelated.tsx", "export const App = () => <div />;")
    if sys.argv[1] != "non-crypto":
        archive.writestr("core.py", "import hashlib\\nhashlib.md5(b'fixture')\\nhashlib.sha256(b'fixture')\\n")
        archive.writestr("consumer.py", "import core\\n")
    if sys.argv[1] == "partial":
        archive.writestr("broken.py", "import @")
        archive.writestr("package.json", '{"dependencies":null}')
sys.stdout.buffer.write(stream.getvalue())
`, mode], { cwd: root });
}

async function submit(page: Page, data: Buffer) {
  await expect(page.getByText(/up to .* per ZIP/i)).toBeVisible();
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
    await expect(page.getByText(/up to 24 MiB per ZIP/i)).toBeVisible();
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
  await expect(page.getByText(/up to 24 MiB per ZIP/i)).toBeVisible();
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
    await expect(page.getByRole("progressbar", { name: "ZIP upload progress" })).toBeVisible();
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
  await expect(page.getByRole("cell").getByText("MD5", { exact: true })).toBeVisible();
  await expect(page.getByRole("cell").getByText("core.py:2:1")).toBeVisible();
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
  await expect(page.getByRole("cell").getByText("MD5", { exact: true })).toBeVisible();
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
  await expect(page.getByRole("heading", { name: "Scan expired or unavailable" })).toBeVisible();
});

test("keeps report data scoped to the active scan and renders non-crypto empty states", async ({ page }) => {
  await page.goto("/workspace/new");
  await submit(page, zip());
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  const routes = page.getByRole("navigation", { name: "Scan reports" });
  await routes.getByRole("link", { name: "Findings" }).click();
  await expect(page.getByRole("cell").getByText("MD5", { exact: true })).toBeVisible();
  const original = page.url();

  await page.getByRole("navigation", { name: "Workspace navigation" }).getByRole("link", { name: "New scan" }).click();
  await submit(page, zip("non-crypto"));
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  await routes.getByRole("link", { name: "Findings" }).click();
  await expect(page).not.toHaveURL(original);
  await expect(page.getByRole("heading", { name: "No cryptographic findings" })).toBeVisible();
  await expect(page.getByRole("cell").getByText("MD5", { exact: true })).toHaveCount(0);
  await routes.getByRole("link", { name: "Assessment" }).click();
  await expect(page.getByRole("heading", { name: "No assessments" })).toBeVisible();
  await routes.getByRole("link", { name: "Migration plan" }).click();
  await expect(page.getByRole("heading", { name: "No migration candidates" })).toBeVisible();
  await expect(page.getByText(/Complete structural ordering \(1 component/)).toBeVisible();
  await assertViewport(page);
});
