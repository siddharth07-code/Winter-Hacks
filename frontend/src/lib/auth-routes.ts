export function workspaceDestination(next: string | null) {
  return next && /^\/workspace(?:\/[a-zA-Z0-9_-]+)*\/?$/.test(next) ? next : "/workspace";
}

export function gatewayHref(next: string, failed = false) {
  const query = new URLSearchParams({ next: workspaceDestination(next) });
  if (failed) query.set("error", "1");
  return `/login?${query}`;
}
