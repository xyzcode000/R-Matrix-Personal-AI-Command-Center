import type { ReactNode } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { SessionGate } from "@/components/shell/session-gate";

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <AppShell>
      <SessionGate>{children}</SessionGate>
    </AppShell>
  );
}
