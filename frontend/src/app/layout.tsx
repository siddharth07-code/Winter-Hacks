import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/providers";
import { SiteHeader } from "@/components/navigation";
import "@fontsource-variable/space-grotesk";
import "@fontsource/ibm-plex-mono/400.css";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Qyphra | Discover. Assess. Evolve.", template: "%s | Qyphra" },
  description: "Static cryptographic discovery, risk assessment, and post-quantum migration planning.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a className="skip-link" href="#main">Skip to content</a>
        <Providers>
          <SiteHeader />
          <main id="main" tabIndex={-1}>{children}</main>
          <footer className="site-footer"><div className="shell footer-inner"><span>Qyphra</span><span>Discover. Assess. Evolve.</span></div></footer>
        </Providers>
      </body>
    </html>
  );
}
