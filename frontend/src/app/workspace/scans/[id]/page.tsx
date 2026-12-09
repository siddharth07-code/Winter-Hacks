import type { Metadata } from "next";
import { Scan } from "@/components/scan";

export const metadata: Metadata = { title: "Scan overview" };

export default async function ScanPage({ params }: { params: Promise<{ id: string }> }) {
  return <Scan id={(await params).id} view="overview" />;
}
