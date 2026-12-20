import type { Metadata } from "next";
import { connection } from "next/server";
import { Workspace } from "@/components/workspace";

export const metadata: Metadata = { title: "Workspace" };

export default async function WorkspacePage() {
  // Serve App Router requests through Next.js instead of the static HTML CDN route.
  await connection();
  return <Workspace />;
}
