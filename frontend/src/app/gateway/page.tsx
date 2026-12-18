import { redirect } from "next/navigation";
import { gatewayHref } from "@/lib/auth-routes";

export default async function PreviousGateway({ searchParams }: {
  searchParams: Promise<{ next?: string }>;
}) {
  const { next } = await searchParams;
  redirect(gatewayHref(typeof next === "string" ? next : "/workspace"));
}
