import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  const query = request.nextUrl.searchParams;
  if (!query.has("code") && !query.has("state") && !query.has("error")) return NextResponse.next();
  const url = request.nextUrl.clone();
  url.pathname = "/api/auth/callback";
  return NextResponse.rewrite(url);
}

export const config = { matcher: "/" };
