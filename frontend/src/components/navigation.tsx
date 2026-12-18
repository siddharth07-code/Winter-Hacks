"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowUpRight } from "lucide-react";

export function MarketingFooter() {
  const pathname = usePathname();
  if (pathname !== "/" && pathname !== "/about") return null;

  return (
    <footer className="site-footer">
      <div className="shell footer-inner">
        <Link href="/" className="footer-brand" aria-label="Qyphra home">Qyphra<span>.</span></Link>
        <nav aria-label="Footer navigation" className="footer-nav">
          <Link href="/about">About</Link>
          <Link href="/workspace">Workspace</Link>
          <a href="https://github.com/siddharth07-code/Winter-Hacks">GitHub</a>
          <a href="https://csrc.nist.gov/projects/post-quantum-cryptography">NIST PQC</a>
        </nav>
        <p className="footer-colophon">© {new Date().getUTCFullYear()} Qyphra <span>Built on AWS</span></p>
      </div>
    </footer>
  );
}

export function SiteHeader() {
  const pathname = usePathname();
  const landing = pathname === "/";
  if (pathname.startsWith("/workspace") || pathname === "/gateway" || pathname === "/login") return null;

  return (
    <header className="site-header" data-core-header={landing ? "" : undefined}>
      <div className="shell header-inner">
        <Link href="/" className="wordmark" aria-label="Qyphra home">
          {landing && (
            <svg viewBox="0 0 32 32" width="29" height="29" fill="none" aria-hidden="true" focusable="false">
              <path d="M27 21V10l-11-6-11 6v12l11 6 6-3.3" stroke="currentColor" strokeWidth="2.2" />
              <path d="m16 15 5.3 3v5.1L27 28M16 15l-5.3 3v5.1L16 26" stroke="currentColor" strokeWidth="2.2" />
            </svg>
          )}
          Qyphra{!landing && <span>.</span>}
        </Link>
        <nav aria-label="Main navigation">
          <Link href="/about" aria-current={pathname === "/about" ? "page" : undefined}>
            About
          </Link>
          <Link href="/workspace" aria-current={pathname.startsWith("/workspace") ? "page" : undefined}>
            Workspace <ArrowUpRight size={16} aria-hidden="true" />
          </Link>
        </nav>
      </div>
    </header>
  );
}
