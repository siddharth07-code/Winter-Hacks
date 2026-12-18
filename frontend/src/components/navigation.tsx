"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowUpRight } from "lucide-react";

function QyphraMark({ size = 29 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} fill="none" aria-hidden="true" focusable="false">
      <path d="M27 21V10l-11-6-11 6v12l11 6 6-3.3" stroke="currentColor" strokeWidth="2.2" />
      <path d="m16 15 5.3 3v5.1L27 28M16 15l-5.3 3v5.1L16 26" stroke="currentColor" strokeWidth="2.2" />
    </svg>
  );
}

function isExcludedRoute(pathname: string) {
  return pathname.startsWith("/workspace") || pathname.startsWith("/gateway") || pathname.startsWith("/login");
}

export function MarketingFooter() {
  const pathname = usePathname();
  if (isExcludedRoute(pathname)) return null;

  const year = new Date().getUTCFullYear();

  return (
    <footer className="site-footer">
      <div className="shell footer-inner">
        <div className="footer-left">
          <Link href="/" className="footer-brand" aria-label="Qyphra home">
            <QyphraMark size={16} />
            <span>Qyphra<em className="footer-dot">.</em></span>
          </Link>
          <span className="footer-copy">&copy; {year} Qyphra</span>
        </div>
        <nav aria-label="Footer navigation" className="footer-nav">
          <Link href="/" aria-current={pathname === "/" ? "page" : undefined}>Home</Link>
          <Link href="/about" aria-current={pathname === "/about" ? "page" : undefined}>About</Link>
          <Link href="/workspace">Workspace</Link>
          <a href="https://github.com/siddharth07-code/Winter-Hacks" target="_blank" rel="noreferrer">GitHub</a>
          <a href="https://csrc.nist.gov/projects/post-quantum-cryptography" target="_blank" rel="noreferrer">NIST PQC</a>
        </nav>
        <Link href="/about#architecture" className="footer-aws">Built on AWS</Link>
      </div>
    </footer>
  );
}

export function SiteHeader() {
  const pathname = usePathname();
  const landing = pathname === "/";
  if (isExcludedRoute(pathname)) return null;

  return (
    <header className="site-header" data-core-header={landing ? "" : undefined}>
      <div className="shell header-inner">
        <Link href="/" className="wordmark" aria-label="Qyphra home">
          {landing && <QyphraMark size={29} />}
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
