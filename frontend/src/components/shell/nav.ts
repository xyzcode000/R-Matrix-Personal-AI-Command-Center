import {
  FileText,
  FolderKanban,
  LayoutDashboard,
  MessagesSquare,
  Sparkles,
  Activity,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
};

/** Documents is the home screen after entering. */
export const NAV_ITEMS: NavItem[] = [
  { href: "/documents", label: "Documents", icon: FileText },
  { href: "/chat", label: "Chat", icon: MessagesSquare },
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/memory", label: "Memory", icon: Sparkles },
  { href: "/work", label: "Work", icon: FolderKanban },
  { href: "/status", label: "Status", icon: Activity },
];
