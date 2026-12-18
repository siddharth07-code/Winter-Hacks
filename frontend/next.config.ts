import type { NextConfig } from "next";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

const rootEnv = resolve(process.cwd(), "..", ".env");
if (existsSync(rootEnv)) process.loadEnvFile(rootEnv);

const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  logging: { incomingRequests: { ignore: [/^\/\?.*(?:code|state|error)=/, /^\/api\/auth\//] } },
  distDir: process.env.QYPHRA_SMOKE_TEST === "1" ? ".next/smoke.nosync" : ".next",
};

export default config;
