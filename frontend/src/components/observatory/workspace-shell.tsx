"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Database, PanelLeftClose, PanelLeftOpen, ScanLine } from "lucide-react";
import { useState, type ReactNode } from "react";

export function WorkspaceShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const [collapsed, setCollapsed] = useState(false);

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
      </nav>
    </aside>
    <div className="observatory-content">{children}</div>
  </div>;
}
