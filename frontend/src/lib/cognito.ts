import { createRemoteJWKSet, jwtVerify } from "jose";


export function cognitoConfig() {
  const region = process.env.COGNITO_REGION;
  const pool = process.env.COGNITO_USER_POOL_ID;
  const client = process.env.COGNITO_APP_CLIENT_ID;
  const callback = process.env.NEXT_PUBLIC_COGNITO_REDIRECT_URI;
  if (!region || !pool || !client || !callback ||
      !/^[a-z]{2}(?:-[a-z]+)+-\d+$/.test(region) || !pool.startsWith(`${region}_`) ||
      !/^[a-zA-Z0-9_-]+$/.test(pool) || !/^[a-z0-9]{1,128}$/.test(client)) return null;
  try {
    const redirect = new URL(callback);
    const webUrl = (url: URL) => !url.username && !url.password && !url.hash && !url.search &&
      (url.protocol === "https:" || (url.protocol === "http:" && url.hostname === "localhost"));
    if (!webUrl(redirect) || redirect.pathname !== "/") return null;
    return {
      client, redirect,
      issuer: `https://cognito-idp.${region}.amazonaws.com/${pool}`,
    };
  } catch {
    return null;
  }
}

export type CognitoConfig = NonNullable<ReturnType<typeof cognitoConfig>>;
const jwksCache = new Map<string, ReturnType<typeof createRemoteJWKSet>>();

async function verify(config: CognitoConfig, token: string, identity: boolean) {
  let jwks = jwksCache.get(config.issuer);
  if (!jwks) {
    jwks = createRemoteJWKSet(new URL(`${config.issuer}/.well-known/jwks.json`), { timeoutDuration: 4000 });
    jwksCache.set(config.issuer, jwks);
  }
  const { payload } = await jwtVerify(token, jwks, {
    issuer: config.issuer,
    algorithms: ["RS256"],
    requiredClaims: ["exp", "iat", "sub", "token_use"],
    ...(identity ? { audience: config.client } : {}),
  });
  if (!payload.sub || payload.sub.length > 128 || !Number.isSafeInteger(payload.exp) ||
      payload.token_use !== (identity ? "id" : "access") ||
      (identity ? payload.aud !== config.client :
        payload.client_id !== config.client || payload.aud !== undefined)) {
    throw new Error("Invalid Cognito token");
  }
  return payload as typeof payload & { sub: string; exp: number };
}

export async function verifiedSession(config: CognitoConfig, access: string) {
  const { sub, exp } = await verify(config, access, false);
  return { subject: sub, expiresAt: exp * 1000, accessToken: access };
}

export class ProviderError extends Error {
  constructor(readonly code: string) {
    super("Cognito request failed");
  }
}

type Result = { AccessToken?: string; IdToken?: string; RefreshToken?: string };
type Operation = "InitiateAuth" | "SignUp" | "ConfirmSignUp" | "ResendConfirmationCode" |
  "ForgotPassword" | "ConfirmForgotPassword" | "GetTokensFromRefreshToken" | "RevokeToken";

export async function cognito(config: CognitoConfig, operation: Operation, fields: object) {
  const response = await fetch(new URL("/", config.issuer), {
    method: "POST",
    headers: {
      "Content-Type": "application/x-amz-json-1.1",
      "X-Amz-Target": "AWSCognitoIdentityProviderService." + operation,
    },
    body: JSON.stringify({ ...fields, ClientId: config.client }),
    cache: "no-store", redirect: "error", signal: AbortSignal.timeout(6000),
  });
  const body: { __type?: string; message?: string; AuthenticationResult?: Result; UserConfirmed?: boolean } =
    await response.json();
  if (!response.ok) {
    const code = body.__type?.split("#").pop();
    if (operation === "InitiateAuth" && code === "InvalidParameterException" &&
        body.message === "USER_PASSWORD_AUTH flow not enabled for this client") {
      throw new ProviderError("PasswordFlowDisabled");
    }
    throw new ProviderError(code ?? "Unavailable");
  }
  return body;
}

export async function exchange(config: CognitoConfig, result?: Result, initial = false) {
  const { AccessToken: access, IdToken: id, RefreshToken: refresh } = result ?? {};
  if (typeof access !== "string" || access.length > 3800 ||
      typeof id !== "string" || id.length > 12000 || (initial && !refresh) ||
      (refresh !== undefined && (typeof refresh !== "string" ||
        !/^[\x21-\x7e]{1,3800}$/.test(refresh) || encodeURIComponent(refresh).length > 3800))) {
    throw new Error("Incomplete Cognito session");
  }
  const session = await verifiedSession(config, access);
  const identity = await verify(config, id, true);
  if (identity.sub !== session.subject) throw new Error("Invalid Cognito identity");
  return { session, refresh };
}
