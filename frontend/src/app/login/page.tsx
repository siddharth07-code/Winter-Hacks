import type { Metadata } from "next";
import { QuantumGateway } from "@/components/gateway/quantum-gateway";
import { workspaceDestination } from "@/lib/auth-routes";

export const metadata: Metadata = { title: "Quantum Gateway" };

export default async function GatewayPage({ searchParams }: {
  searchParams: Promise<{ next?: string | string[]; error?: string | string[] }>;
}) {
  const query = await searchParams;
  const destination = workspaceDestination(typeof query.next === "string" ? query.next : null);
  return <QuantumGateway destination={destination} failed={query.error === "1"} />;
}
