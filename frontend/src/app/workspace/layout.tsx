import type { ReactNode } from "react";
import { WorkspaceShell } from "@/components/observatory/workspace-shell";
import "./observatory.css";

export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  return <WorkspaceShell>{children}</WorkspaceShell>;
}
