import { NextRequest, NextResponse } from "next/server";
import {
  cognitoConfig, exchange, cognito, ProviderError, verifiedSession,
  type CognitoConfig,
} from "@/lib/cognito";


type Route = { params: Promise<{ action: string }> };
const privateHeaders = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" };
const names = { access: "qyphra-access", refresh: "qyphra-refresh" };

function name(config: CognitoConfig, field: keyof typeof names) {
  return config.redirect.protocol === "https:" ? `__Host-${names[field]}` : names[field];
}

function cookie(response: NextResponse, config: CognitoConfig, field: keyof typeof names, value: string, maxAge?: number) {
  response.cookies.set(name(config, field), value, {
    httpOnly: true, secure: config.redirect.protocol === "https:", sameSite: "lax", path: "/", maxAge,
  });
}

function json(body: object, status = 200) {
  return NextResponse.json(body, { status, headers: privateHeaders });
}

function storeSession(response: NextResponse, config: CognitoConfig, result: Awaited<ReturnType<typeof exchange>>) {
  cookie(response, config, "access", result.session.accessToken,
    Math.max(0, Math.floor((result.session.expiresAt - Date.now()) / 1000)));
  if (result.refresh) cookie(response, config, "refresh", result.refresh);
}

function clearSession(response: NextResponse, config: CognitoConfig) {
  cookie(response, config, "access", "", 0);
  cookie(response, config, "refresh", "", 0);
}

async function credentials(request: NextRequest, config: CognitoConfig, action: string) {
  const length = Number(request.headers.get("content-length"));
  if (request.headers.get("content-type") !== "application/json" ||
      !Number.isInteger(length) || length < 2 || length > 8192) {
    return json({ error: "Invalid sign-in request." }, 400);
  }
  const input = await request.json().catch(() => null);
  const Username = typeof input?.email === "string" ? input.email.trim() : "";
  const Password = input?.password;
  const ConfirmationCode = input?.code;
  if (Username.length > 128 || !/^[^\s@]+@[^\s@]+$/.test(Username) ||
      (["sign-in", "sign-up", "reset"].includes(action) &&
        (typeof Password !== "string" || !Password || Password.length > 256)) ||
      (["verify", "reset"].includes(action) &&
        (typeof ConfirmationCode !== "string" || !/^\S{1,128}$/.test(ConfirmationCode)))) {
    return json({ error: "Check the details and try again." }, 400);
  }
  const sent = () => json({ step: action === "forgot" ? "reset" : "verify" });
  try {
    switch (action) {
      case "sign-in": {
        const result = await cognito(config, "InitiateAuth", {
          AuthFlow: "USER_PASSWORD_AUTH", AuthParameters: { USERNAME: Username, PASSWORD: Password },
        });
        if (!result.AuthenticationResult) return json({ error: "Additional authentication required. Contact support." }, 403);
        const tokens = await exchange(config, result.AuthenticationResult, true);
        const response = json({ step: "complete" });
        storeSession(response, config, tokens);
        return response;
      }
      case "sign-up": {
        const result = await cognito(config, "SignUp", {
          Username, Password, UserAttributes: [{ Name: "email", Value: Username }],
        });
        return result.UserConfirmed ? json({ step: "sign-in" }) : sent();
      }
      case "resend":
        await cognito(config, "ResendConfirmationCode", { Username });
        return sent();
      case "verify":
        await cognito(config, "ConfirmSignUp", { Username, ConfirmationCode });
        return json({ step: "sign-in" });
      case "forgot":
        await cognito(config, "ForgotPassword", { Username });
        return sent();
      case "reset":
        await cognito(config, "ConfirmForgotPassword", { Username, ConfirmationCode, Password });
        return json({ step: "sign-in" });
      default:
        return json({ error: "Authentication endpoint unavailable." }, 404);
    }
  } catch (error) {
    if (error instanceof ProviderError) {
      switch (error.code) {
        case "PasswordFlowDisabled":
          return json({ error: "Email sign-in is disabled for this Cognito app client. An administrator must enable ALLOW_USER_PASSWORD_AUTH." }, 503);
        case "UserNotConfirmedException":
          if (action === "sign-in") return json({ step: "verify" });
          break;
        case "PasswordResetRequiredException":
          return json({ step: "forgot" });
        case "UsernameExistsException":
          if (action === "sign-up") return sent();
          break;
        case "UserNotFoundException":
        case "NotAuthorizedException":
          if (action === "forgot" || action === "resend") return sent();
          return json({ error: "Check your details and try again." }, 400);
        case "InvalidPasswordException":
          return json({ error: "Choose a stronger password with upper and lowercase letters, numbers and symbols." }, 400);
        case "CodeMismatchException":
        case "ExpiredCodeException":
          return json({ error: "Invalid or expired code. Request a new code or try again." }, 400);
        case "TooManyRequestsException":
        case "LimitExceededException":
          return json({ error: "Too many attempts. Try again later." }, 429);
      }
    }
    return json({ error: "Authentication unavailable. Please try again later." }, 503);
  }
}

export async function POST(request: NextRequest, route: Route) {
  const { action } = await route.params;
  const config = cognitoConfig();
  if (!config) return json({ error: "Cognito sign-in is unavailable." }, 503);
  if (request.headers.get("origin") !== config.redirect.origin ||
      request.nextUrl.origin !== config.redirect.origin) {
    return json({ error: "Authentication request rejected." }, 403);
  }
  const refresh = request.cookies.get(name(config, "refresh"))?.value;
  if (action === "logout") {
    if (refresh) {
      try {
        await cognito(config, "RevokeToken", { Token: refresh });
      } catch {
        // Clear local cookies even if remote revocation is unavailable.
      }
    }
    const response = json({ logoutUrl: config.redirect.href });
    clearSession(response, config);
    return response;
  }
  if (action !== "session") return credentials(request, config, action);
  const access = request.cookies.get(name(config, "access"))?.value;
  if (access && request.headers.get("x-qyphra-refresh") !== "1") {
    try {
      const session = await verifiedSession(config, access);
      if (session.expiresAt > Date.now() + 60_000) return json(session);
    } catch {
      // A signed-in browser can recover using its refresh cookie.
    }
  }
  const unauthorized = () => {
    const response = json({ error: "Sign in to access the scan workspace." }, 401);
    clearSession(response, config);
    return response;
  };
  if (!refresh) return unauthorized();
  try {
    const tokens = await cognito(config, "GetTokensFromRefreshToken", { RefreshToken: refresh });
    const result = await exchange(config, tokens.AuthenticationResult);
    const response = json(result.session);
    storeSession(response, config, result);
    return response;
  } catch (error) {
    if (error instanceof ProviderError && ["NotAuthorizedException", "RefreshTokenReuseException", "UserNotFoundException"].includes(error.code)) return unauthorized();
    return json({ error: "Could not restore the session. Try again." }, 503);
  }
}
