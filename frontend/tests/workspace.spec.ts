import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { randomUUID } from "node:crypto";
import { mkdirSync, rmSync } from "node:fs";

const root = fileURLToPath(new URL("../../", import.meta.url));

function zip(partial = false): Buffer {
  return execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
stream = io.BytesIO()
with zipfile.ZipFile(stream, "w") as archive:
    archive.writestr("core.py", "import hashlib\\nhashlib.md5(b'fixture')\\n")
    archive.writestr("consumer.py", "import core\\n")
    if sys.argv[1] == "partial":
        archive.writestr("broken.py", "import @")
        archive.writestr("package.json", '{"dependencies":null}')
sys.stdout.buffer.write(stream.getvalue())
`, partial ? "partial" : "complete"], { cwd: root });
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
  await page.screenshot({ path: testInfo.outputPath("landing.png") });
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
  await page.screenshot({ path: testInfo.outputPath("findings.png") });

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
  await expect(page.getByRole("heading", { name: "core" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "consumer" })).toBeVisible();
  await expect(page.getByText("After step 1")).toBeVisible();

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download CBOM" }).click();
  expect((await downloading).suggestedFilename()).toMatch(/\.cbom\.json$/);
  await page.getByRole("navigation", { name: "Workspace navigation" }).getByRole("link", { name: "Repository scans" }).click();
  await expect(page.getByRole("link", { name: new RegExp(new URL(overview).pathname.split("/").at(-1)!) })).toBeVisible();
  expect(errors).toEqual([]);
});

test("partial reports, failed archives, and unknown scan IDs", async ({ page }) => {
  await page.goto("/workspace/new");
  await submit(page, zip(true));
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
