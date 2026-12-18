import { defineConfig, devices } from "@playwright/test";
import { fileURLToPath } from "node:url";

const frontend = fileURLToPath(new URL(".", import.meta.url));
const repository = fileURLToPath(new URL("../", import.meta.url));
const web = "http://localhost:3300";
const api = "http://127.0.0.1:8300";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 45_000,
  use: {
    baseURL: web,
    channel: process.env.QYPHRA_BROWSER_CHANNEL || undefined,
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"], reducedMotion: "reduce" } },
  ],
  webServer: [
    {
      command: "uv run --locked uvicorn --app-dir tests browser_auth_app:app --host 127.0.0.1 --port 8300 --workers 1 --no-proxy-headers --no-access-log",
      cwd: repository,
      env: { QYPHRA_API_CORS_ORIGINS: web, QYPHRA_API_MAX_UPLOAD_BYTES: String(24 * 1024 * 1024) },
      url: `${api}/api/v1/health`,
    },
    {
      command: "npm exec -- next dev --hostname 127.0.0.1 --port 3300",
      cwd: frontend,
      env: {
        NEXT_PUBLIC_QYPHRA_API_URL: api, QYPHRA_SMOKE_TEST: "1",
        NODE_OPTIONS: `--import=${new URL("./tests/cognito-fetch.mjs", import.meta.url).href}`,
        COGNITO_REGION: "us-east-1", COGNITO_USER_POOL_ID: "us-east-1_TestPool",
        COGNITO_APP_CLIENT_ID: "testclient", COGNITO_DOMAIN: "https://qyphra-cognito.test",
        NEXT_PUBLIC_COGNITO_REDIRECT_URI: `${web}/`, NEXT_PUBLIC_COGNITO_LOGOUT_URI: `${web}/`,
      },
      url: web,
    },
  ],
});
