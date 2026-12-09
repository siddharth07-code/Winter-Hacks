import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowRight, Plus } from "lucide-react";

export function NewScanLink({ children = "New scan" }: { children?: ReactNode }) {
  return <Link className="button button-primary" href="/workspace/new"><Plus size={17} aria-hidden="true" />{children}</Link>;
}

export function InlineLink({ href, children }: { href: string; children: ReactNode }) {
  return <Link className="inline-link" href={href}>{children}<ArrowRight size={16} aria-hidden="true" /></Link>;
}

export function Notice({
  title, children, action, tone = "neutral",
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  tone?: "neutral" | "warning" | "error";
}) {
  return (
    <section className="notice" data-tone={tone} role={tone === "error" ? "alert" : undefined}>
      <h2>{title}</h2>
      {children && <div className="notice-copy">{children}</div>}
      {action && <div className="notice-action">{action}</div>}
    </section>
  );
}

export function Tag({ label }: { label: string }) {
  return <span className="tag" data-tone={label.toLowerCase()}>{label.replaceAll("_", " ")}</span>;
}

export function StatLine({ values }: { values: readonly (readonly [string, number])[] }) {
  return (
    <dl className="stat-line">
      {values.map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{count.toLocaleString("en-US")}</dd></div>)}
    </dl>
  );
}
