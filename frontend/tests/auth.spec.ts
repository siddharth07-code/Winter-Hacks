import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { signInFixture } from "./auth-fixture";


const local = "http://localhost:3300";
const root = fileURLToPath(new URL("../../", import.meta.url));

async function pauseSessionValidation(page: Page) {
  let resume!: () => void;
  const pending = new Promise<void>((resolve) => { resume = resolve; });
  await page.route("**/api/auth/session", async (route) => {
    await pending;
    await route.continue();
  }, { times: 1 });
  return resume;
}

async function expectPendingWorkspace(page: Page) {
  await expect(page.getByRole("navigation", { name: "Workspace navigation" })).toBeVisible();
  await expect(page.locator(".observatory-content")).toHaveAttribute("aria-busy", "true");
  await expect(page.locator(".workspace-session-skeleton")).toBeVisible();
  await expect(page.getByLabel("Repository ZIP")).toHaveCount(0);
  await expect(page.getByText("Checking your session", { exact: false })).toHaveCount(0);
}

test("keeps protected content hidden while session validation leads to sign-in", async ({ page }) => {
  const resume = await pauseSessionValidation(page);
  try {
    await page.goto("/workspace/new");
    await expectPendingWorkspace(page);
  } finally {
    resume();
  }
  await expect(page).toHaveURL(/\/login\?next=%2Fworkspace%2Fnew$/);
  await expect(page.getByLabel("Repository ZIP")).toHaveCount(0);
});

test("direct sign-in, refresh, logout and account isolation", async ({ page, context }) => {
  await page.goto("/workspace/new");
  await expect(page.getByRole("heading", { name: "Welcome back." })).toBeVisible();
  await expect(page.getByLabel("Repository ZIP")).toHaveCount(0);
  await page.getByLabel("Email address").fill("alice@example.test");
  await page.getByLabel("Password", { exact: true }).fill("Fixture!123");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace\/new$/);
  await expect(page.getByLabel("Repository ZIP")).toBeAttached();
  const cookies = await context.cookies();
  expect(cookies.filter((cookie) => /^qyphra-(?:access|refresh)$/.test(cookie.name))
    .map((cookie) => [cookie.name, cookie.httpOnly, cookie.sameSite]).sort()).toEqual([
    ["qyphra-access", true, "Lax"], ["qyphra-refresh", true, "Lax"],
  ]);
  expect(await page.evaluate(() => document.cookie)).not.toMatch(/qyphra-(access|refresh)/);
  const originalRefresh = cookies.find((cookie) => cookie.name === "qyphra-refresh")?.value;
  await context.clearCookies({ name: "qyphra-access" });
  const resume = await pauseSessionValidation(page);
  try {
    await page.reload();
    await expectPendingWorkspace(page);
  } finally {
    resume();
  }
  await expect(page.getByLabel("Repository ZIP")).toBeAttached();
  await expect(page.locator(".workspace-session-skeleton")).toHaveCount(0);
  const rotatedRefresh = (await context.cookies()).find((cookie) => cookie.name === "qyphra-refresh")?.value;
  expect(Boolean(rotatedRefresh && rotatedRefresh !== originalRefresh)).toBe(true);
  expect((await page.request.post("/api/auth/session", { headers: { Origin: "https://outside.invalid" } })).status()).toBe(403);

  const archive = execFileSync("uv", ["run", "--locked", "python", "-c", `
import io, sys, zipfile
archive = io.BytesIO()
with zipfile.ZipFile(archive, "w") as output:
    output.writestr("private-source.py", "import hashlib\\nhashlib.md5(b'fixture')\\n")
sys.stdout.buffer.write(archive.getvalue())
`], { cwd: root });
  await page.getByLabel("Repository ZIP").setInputFiles({
    name: "audit.zip", mimeType: "application/zip", buffer: archive,
  });
  await page.getByRole("button", { name: "Upload and scan" }).click();
  await expect(page.getByRole("status").getByText(/^completed$/i)).toBeVisible();
  await page.getByRole("navigation", { name: "Scan reports" }).getByRole("link", { name: "Findings" }).click();
  const findingsUrl = page.url();
  await expect(page.getByText("private-source.py:2:1", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(`${local}/`);
  expect(await page.evaluate(() => sessionStorage.getItem("qyphra.recent-scans.v1:alice"))).toBeNull();
  expect((await context.cookies()).some((cookie) => /^qyphra-(?:access|refresh)$/.test(cookie.name))).toBe(false);

  await signInFixture(page, "bob");
  await page.goto("/workspace");
  await expect(page.getByText("No scans in this session.")).toBeVisible();
  await page.goto(findingsUrl);
  await expect(page.getByRole("heading", { name: "Scan unavailable" })).toBeVisible();
  await expect(page.getByText("private-source.py:2:1", { exact: true })).toHaveCount(0);
});

test("rejects foreign origins, wrong credentials, challenges and mismatched identities", async ({ page }) => {
  for (const [name, status] of [["foreign", 403], ["invalid", 400], ["challenge", 403], ["mismatch", 503]] as const) {
    const response = await page.request.post("/api/auth/sign-in", {
      headers: { Origin: name === "foreign" ? "https://outside.invalid" : local },
      data: { email: name+"@example.test", password: name === "invalid" ? "wrong" : "Fixture!123" },
    });
    expect(response.status()).toBe(status);
    expect(response.headers()["set-cookie"]).toBeUndefined();
    expect(await response.text()).not.toMatch(/private diagnostic|Fixture|Token/);
  }
  await page.goto("/workspace/sample");
  await expect(page.getByRole("heading", { name: "Sample audit", exact: true })).toBeVisible();
});
