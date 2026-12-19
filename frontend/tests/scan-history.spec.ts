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

test("scan deletion confirms, cancels, deletes, and handles API failure without navigating", async ({ page }) => {
  await signInFixture(page);
  const completedId = "33333333-3333-4333-8333-333333333333";
  const activeId = "44444444-4444-4444-8444-444444444444";
  const cors = { "access-control-allow-origin": "http://localhost:3300" };
  let items = [
    { id: completedId, state: "completed", created_at: "2026-12-19T12:00:00Z" },
    { id: activeId, state: "running", created_at: "2026-12-19T12:01:00Z" },
  ];
  let deleteCalls = 0;
  let shouldFailDelete = true;

  await page.route("http://127.0.0.1:8300/api/v1/scans**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "OPTIONS") {
      return route.fulfill({
        status: 200,
        headers: {
          ...cors,
          "access-control-allow-methods": "GET,POST,DELETE",
          "access-control-allow-headers": "authorization,content-type",
        },
      });
    }
    if (url.pathname === "/api/v1/scans" && req.method() === "GET") {
      return route.fulfill({
        headers: cors,
        json: { persistent: true, scans: items, next_cursor: null },
      });
    }
    if (url.pathname === `/api/v1/scans/${activeId}` && req.method() === "GET") {
      return route.fulfill({
        headers: cors,
        json: { id: activeId, state: "running", created_at: "2026-12-19T12:01:00Z" },
      });
    }
    if (url.pathname === `/api/v1/scans/${completedId}` && req.method() === "DELETE") {
      expect(req.headers().authorization).toMatch(/^Bearer /);
      deleteCalls++;
      if (shouldFailDelete) {
        return route.fulfill({
          status: 409,
          headers: cors,
          json: { error: { code: "scan_in_progress", message: "Wait for the scan to finish before deleting it." } },
        });
      }
      items = items.filter((item) => item.id !== completedId);
      return route.fulfill({ status: 204, headers: cors });
    }
    return route.continue();
  });

  await page.goto("/workspace");
  await expect(page.getByRole("link", { name: new RegExp(completedId) })).toBeVisible();
  await expect(page.getByRole("button", { name: `Cannot delete active scan ${activeId}` })).toBeDisabled();

  // Open dialog and verify cancel sends no DELETE and does not navigate.
  const trash = page.getByRole("button", { name: `Delete scan ${completedId}` });
  await trash.click();
  await expect(page).toHaveURL(/\/workspace$/);
  const dialog = page.getByRole("dialog", { name: "Delete scan" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("permanently removes");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
  expect(deleteCalls).toBe(0);

  // Confirm delete when backend returns 409 error: dialog remains open with alert.
  await trash.click();
  await dialog.getByRole("button", { name: "Delete scan" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Wait for the scan to finish before deleting it.");
  await expect(page.getByRole("link", { name: new RegExp(completedId) })).toBeVisible();
  expect(deleteCalls).toBe(1);

  // Retry succeeds (204), closes dialog, refreshes history, removes row.
  shouldFailDelete = false;
  await dialog.getByRole("button", { name: "Delete scan" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("link", { name: new RegExp(completedId) })).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: `Deleted scan ${completedId}` })).toBeVisible();
  expect(deleteCalls).toBe(2);
});
