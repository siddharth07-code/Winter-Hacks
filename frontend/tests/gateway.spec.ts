import { expect, test } from "@playwright/test";
import { signInFixture } from "./auth-fixture";

test("gateway uses the split layout and supports registration and recovery", async ({ page, isMobile }) => {
  if (isMobile) await page.setViewportSize({ width: 320, height: 660 });
  await page.goto("/");
  await page.getByRole("link", { name: "Start a scan" }).click();
  await expect(page).toHaveURL(/\/login\?next=%2Fworkspace%2Fnew$/);
  const gateway = page.getByRole("region", { name: "Quantum Gateway" });
  const canvas = gateway.locator("canvas");
  const heading = gateway.getByRole("heading", { name: "Welcome back." });
  const signup = gateway.getByRole("button", { name: "Create an account" });
  await expect(canvas).toBeVisible();
  await expect(heading).toBeVisible();
  const [art, copy] = await Promise.all([canvas.boundingBox(), heading.boundingBox()]);
  if (isMobile) expect(art!.y + art!.height).toBeLessThan(copy!.y);
  else expect(art!.width / page.viewportSize()!.width).toBeCloseTo(.65, 2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await signup.click();
  await page.getByLabel("Email address").fill("alice@example.test");
  await page.getByLabel("New password", { exact:true }).fill("Fixture!123");
  await page.getByRole("button", { name: "Show password" }).click();
  await expect(page.getByLabel("New password", { exact:true })).toHaveAttribute("type","text");
  await signup.click();
  const code = page.getByLabel("Verification code");
  await code.fill("111111");
  await code.press("Enter");
  await expect(gateway.getByRole("alert")).toContainText("Invalid or expired");
  await page.getByRole("button",{name:"Resend code"}).click();
  await expect(page.getByRole("status")).toContainText("Check your email");
  await code.fill("123456");
  await code.press("Enter");
  await page.getByRole("button",{name:"Forgot password?"}).click();
  await page.getByRole("button",{name:"Send reset code"}).click();
  await code.fill("123456");
  await page.getByLabel("New password", { exact:true }).fill("Fixture!123");
  await page.getByRole("button",{name:"Reset password"}).click();
  await expect(heading).toBeVisible();
  await page.getByLabel("Password", {exact:true}).fill("Fixture!123");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/workspace\/new$/);
  await expect(page.getByLabel("Repository ZIP")).toBeAttached();
});

test("authenticated visitors start a scan without visiting the gateway", async ({ page }) => {
  await signInFixture(page);
  await page.goto("/");
  const gatewayRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/login") gatewayRequests.push(request.url());
  });
  await page.getByRole("link", { name: "Start a scan" }).click();
  await expect(page.getByLabel("Repository ZIP")).toBeAttached();
  await expect(page).toHaveURL(/\/workspace\/new$/);
  expect(gatewayRequests).toHaveLength(0);
});

test("lattice rendering pauses when hidden or reduced and leaves the home link active", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    const counts = { draws: 0 };
    Object.defineProperty(window, "gatewayDraws", { get: () => counts.draws });
    const fillRect = CanvasRenderingContext2D.prototype.fillRect;
    CanvasRenderingContext2D.prototype.fillRect = function (...args) {
      if (this.fillStyle === "#070a08" && this.canvas.closest("[data-quantum-gateway]")) counts.draws++;
      return fillRect.apply(this, args);
    };
  });
  const draws = () => page.evaluate(() => (window as Window & { gatewayDraws?: number }).gatewayDraws ?? 0);
  await page.goto("/login");
  const canvas = page.locator("[data-quantum-gateway] canvas");
  await expect.poll(draws).toBeGreaterThan(3);
  expect(await canvas.evaluate((node: HTMLCanvasElement) => node.width / node.clientWidth)).toBeLessThanOrEqual(1.65);
  const verifyLatticeColors = async () => {
    const colors = await canvas.evaluate((node: HTMLCanvasElement) => {
      const pixelCount = node.width * node.height;
      const { data } = node.getContext("2d")!.getImageData(0, 0, node.width, node.height);
      let gold = 0;
      let emerald = 0;
      for (let i = 0; i < data.length; i += 4) {
        const r = data[i], g = data[i + 1], b = data[i + 2];
        if (r >= 110 && r >= g + 7 && g >= b + 12) gold++;
        if (g >= 92 && g >= r + 22 && g >= b + 12) emerald++;
      }
      return { gold: gold / pixelCount, emerald: emerald / pixelCount };
    });
    expect(colors.gold).toBeGreaterThan(0.001);
    expect(colors.emerald).toBeGreaterThan(0.0002);
  };
  await page.waitForTimeout(1500);
  await verifyLatticeColors();
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  const hidden = await draws();
  await page.waitForTimeout(180);
  expect(await draws()).toBe(hidden);
  await page.evaluate(() => {
    Reflect.deleteProperty(document, "hidden");
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect.poll(draws).toBeGreaterThan(hidden);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(async () => {
    const frame = await draws();
    await page.waitForTimeout(125);
    return (await draws()) - frame;
  }).toBe(0);
  await verifyLatticeColors();
  await page.getByRole("link", { name: "Return home" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(canvas).toHaveCount(0);
});
