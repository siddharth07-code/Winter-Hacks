import type { Metadata } from "next";
import { NewScan } from "@/components/workspace";

export const metadata: Metadata = { title: "New scan" };

export default function NewScanPage() {
  return <NewScan />;
}
