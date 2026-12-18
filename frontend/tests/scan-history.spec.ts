import { expect, test } from "@playwright/test";
import { signInFixture } from "./auth-fixture";

test("workspace loads account scan history and its next page after a reload", async ({ page }) => {
  await signInFixture(page);
  const first = "11111111-1111-4111-8111-111111111111";
  const second = "22222222-2222-4222-8222-222222222222";
  let pages = 0;
  await page.route("http://127.0.0.1:8300/api/v1/scans**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname !== "/api/v1/scans") return route.continue();
    const cursor = url.searchParams.get("cursor");
    expect(cursor).toBe(cursor ? first : null);
    expect(route.request().headers().authorization).toMatch(/^Bearer /);
    pages++;
    await route.fulfill({
      headers: { "access-control-allow-origin": "http://localhost:3300" },
      json: {
        persistent: true,
        scans: [{ id: cursor ? second : first, state: "completed", created_at: "2026-12-17T12:00:00Z" }],
        next_cursor: cursor ? null : first,
      },
    });
  });
  await page.goto("/workspace");
  await expect(page.getByRole("heading", { name: "Scan history" })).toBeVisible();
  await expect(page.getByRole("link", { name: new RegExp(first) })).toBeVisible();
  await page.getByRole("button", { name: "Load more scans" }).click();
  await expect(page.getByRole("link", { name: new RegExp(second) })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("link", { name: new RegExp(first) })).toBeVisible();
  expect(pages).toBe(3);
});
