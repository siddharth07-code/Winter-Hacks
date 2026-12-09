import type { Artifact } from "./api";

export const reportViews = ["findings", "assessment", "dependencies", "migration"] as const;
export type ReportView = (typeof reportViews)[number];

export const reportLabels: Record<ReportView, string> = {
  findings: "Findings",
  assessment: "Assessment",
  dependencies: "Dependency explorer",
  migration: "Migration plan",
};

export const reportArtifacts: Record<ReportView, Artifact> = {
  findings: "findings", assessment: "assessment", dependencies: "graph", migration: "graph",
};

export function isReportView(value: string): value is ReportView {
  return reportViews.some((view) => view === value);
}
