"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Compass, Database, LogOut, PanelLeftClose, PanelLeftOpen, ScanLine } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { QyphraMark } from "@/components/navigation";
import { announceSignIn, restoreSession, signOut, useAuth } from "@/lib/auth-client";
import { gatewayHref } from "@/lib/auth-routes";

function SigningOut() {
  const status = useRef<HTMLDivElement>(null);
  useEffect(() => { status.current?.focus(); }, []);

  return (
    <div className="observatory workspace-signout">
      <div ref={status} className="workspace-signout-panel" role="status" tabIndex={-1}>
        <QyphraMark size={30} />
        <p>Signing out...</p>
        <span className="workspace-signout-progress" aria-hidden="true" />
      </div>
    </div>
  );
}

function SessionSkeleton({ path }: { path: string }) {
  const ledger = path === "/workspace";
  const intake = path === "/workspace/new";
  return (
    <div className="shell work-page workspace-session-skeleton">
      <p className="sr-only" role="status">Loading workspace</p>
      <div aria-hidden="true">
        <div className="page-heading">
          <div className="session-skeleton-heading"><span /><span /></div>
        </div>
        {!ledger && !intake && <div className="report-nav session-skeleton-tabs"><span /><span /><span /></div>}
        <div className={ledger ? "workspace-grid observatory-ledger" : intake ? "observatory-intake" : undefined}>
          <div className="session-skeleton-panel" data-view={intake ? "intake" : path.endsWith("/dependencies") ? "graph" : undefined}>
            <span /><span />
          </div>
        </div>
      </div>
    </div>
  );
}

export function WorkspaceShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [collapsed, setCollapsed] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const auth = useAuth();
  const sample = path === "/workspace/sample";
  const sessionPending = !sample && !auth.session && !logoutError;
  useEffect(() => {
    if (!sample && auth.status === "idle") void restoreSession();
  }, [auth.status, sample]);
  useEffect(() => {
    if (sample || auth.session || auth.status === "idle" || leaving || logoutError) return;
    const failed = new URLSearchParams(window.location.search).get("auth") === "failed";
    router.replace(gatewayHref(path, failed));
  }, [auth.session, auth.status, leaving, logoutError, path, router, sample]);
  useEffect(() => {
    const url = new URL(window.location.href);
    if (auth.session && url.searchParams.get("auth") === "complete") {
      url.searchParams.delete("auth");
      window.history.replaceState(null, "", url);
      announceSignIn(auth.session.subject);
    }
  }, [auth.session]);
  const leave = () => {
    setLeaving(true);
    setLogoutError("");
    void signOut().catch((error: Error) => {
      setLogoutError(error.message);
      setLeaving(false);
    });
  };

  if (leaving) return <SigningOut />;

  return <div className="observatory" data-rail-collapsed={collapsed}>
    <aside className="observatory-rail">
      <div className="rail-heading">
        <Link className="rail-brand wordmark" href="/" aria-label="Qyphra home">Q<span className="rail-wordmark">yphra</span><span className="rail-dot">.</span></Link>
        <button className="rail-toggle" type="button" aria-expanded={!collapsed}
          aria-controls="observatory-navigation" aria-label={collapsed ? "Expand workspace navigation" : "Collapse workspace navigation"}
          title={collapsed ? "Expand workspace navigation" : "Collapse workspace navigation"}
          onClick={() => setCollapsed(!collapsed)}>
          {collapsed ? <PanelLeftOpen size={16} aria-hidden="true" /> : <PanelLeftClose size={16} aria-hidden="true" />}
        </button>
      </div>
      <nav className="rail-links" id="observatory-navigation" aria-label="Workspace navigation">
        <Link href="/workspace" aria-label="Repository scans" title={collapsed ? "Repository scans" : undefined}
          aria-current={path === "/workspace" ? "page" : path.startsWith("/workspace/scans/") ? "location" : undefined}>
          <Database size={16} aria-hidden="true" /><span>Repository scans</span>
        </Link>
        <Link href="/workspace/new" aria-label="New scan" title={collapsed ? "New scan" : undefined}
          aria-current={path === "/workspace/new" ? "page" : undefined}>
          <ScanLine size={16} aria-hidden="true" /><span>New scan</span>
        </Link>
        <Link href="/about" aria-label="About Qyphra" title={collapsed ? "About Qyphra" : undefined}>
          <Compass size={16} aria-hidden="true" /><span>About</span>
        </Link>
        {auth.status === "signed-in" && <button className="icon-button" type="button" aria-label="Sign out" title="Sign out" onClick={leave}>
          <LogOut size={16} aria-hidden="true" />
        </button>}
        {sessionPending && <div className="session-skeleton-action" aria-hidden="true" />}
      </nav>
    </aside>
    <div key={path} className="observatory-content" aria-busy={sessionPending || undefined}>
      {sessionPending ? <SessionSkeleton path={path} /> : !logoutError || sample ? children :
        <section className="shell work-page" aria-label="Workspace sign-in">
          <p role="alert">{logoutError}</p>
          <button className="button button-secondary" type="button" onClick={leave}>Retry sign-out</button>
        </section>}
    </div>
  </div>;
}
