import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Scan } from "@/components/scan";
import { isReportView, reportLabels } from "@/lib/views";

type Props = { params: Promise<{ id: string; view: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { view } = await params;
  return { title: isReportView(view) ? reportLabels[view] : "Unknown report" };
}

export default async function ReportPage({ params }: Props) {
  const { id, view } = await params;
  if (!isReportView(view)) notFound();
  return <Scan id={id} view={view} />;
}
