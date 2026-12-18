import { expect, type APIRequestContext, type Page } from "@playwright/test";

const fixture = "http://127.0.0.1:8300/test-auth";

export async function fixtureBearer(request: APIRequestContext, subject = "alice") {
  const response = await request.get(`${fixture}/access?subject=${encodeURIComponent(subject)}`);
  return `Bearer ${(await response.json()).accessToken}`;
}

export async function signInFixture(page: Page, subject = "alice") {
  const response = await page.request.post("/api/auth/sign-in", {
    headers: { Origin: "http://localhost:3300" },
    data: { email: subject + "@example.test", password: "Fixture!123" },
  });
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ step: "complete" });
}
