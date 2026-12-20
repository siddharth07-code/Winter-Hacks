import type { Metadata } from "next";
import { connection } from "next/server";
import { NewScan } from "@/components/workspace";

export const metadata: Metadata = { title: "New scan" };

export default async function NewScanPage() {
  // Serve App Router requests through Next.js instead of the static HTML CDN route.
  await connection();
  return <NewScan />;
}
