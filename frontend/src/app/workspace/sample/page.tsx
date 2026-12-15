import type { Metadata } from "next";
import Link from "next/link";
import { FindingReport } from "@/components/reports";
import { sampleAudit } from "./audit-data";

export const metadata: Metadata = { title: "Sample audit" };

export default function SampleAuditPage() {
  return (
    <div className="shell work-page" data-report-view="findings">
      <header className="page-heading scan-heading">
        <div>
          <h1>Sample audit</h1>
          <p>Read-only findings from a fixture repository.</p>
        </div>
        <Link className="button button-secondary" href="/workspace/new">Start a real scan</Link>
      </header>
      <FindingReport data={sampleAudit.findings} sample={sampleAudit} />
    </div>
  );
}
