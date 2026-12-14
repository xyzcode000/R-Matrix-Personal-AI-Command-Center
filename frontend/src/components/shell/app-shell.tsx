"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";

import { NAV_ITEMS } from "@/components/shell/nav";
import { cn } from "@/lib/cn";

/**
 * The app frame: a left rail from 1024 px, a bottom tab bar below it, one skip
 * link, and focus moved to the page heading after navigation.
 */
export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const mainRef = useRef<HTMLElement>(null);
  const firstRender = useRef(true);

  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    const heading = mainRef.current?.querySelector<HTMLElement>("h1");
    heading?.focus();
  }, [pathname]);

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_1fr]">
      <a href="#main" className="skip-link">
        Skip to content
      </a>

      <nav aria-label="Main" className="border-line lg:h-dvh lg:border-r">
        <div className="flex items-center justify-between px-5 py-4 lg:block">
          <Link href="/documents" className="font-display text-xl leading-none">
            R Matrix
          </Link>
          <ul className="hidden flex-col gap-1 pt-8 lg:flex">
            {NAV_ITEMS.map((item) => (
              <li key={item.href}>
                <NavLink item={item} active={pathname === item.href} variant="rail" />
              </li>
            ))}
          </ul>
        </div>
        <ul className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-6 border-t border-line bg-linen pb-[env(safe-area-inset-bottom)] lg:hidden">
          {NAV_ITEMS.map((item) => (
            <li key={item.href}>
              <NavLink item={item} active={pathname === item.href} variant="tab" />
            </li>
          ))}
        </ul>
      </nav>

      <main
        id="main"
        ref={mainRef}
        className="mx-auto w-full max-w-5xl px-5 pb-28 pt-6 sm:px-8 lg:pb-16 lg:pt-10"
      >
        {children}
      </main>
    </div>
  );
}

function NavLink({
  item,
  active,
  variant,
}: {
  item: (typeof NAV_ITEMS)[number];
  active: boolean;
  variant: "rail" | "tab";
}) {
  const Icon = item.icon;

  if (variant === "rail") {
    return (
      <Link
        href={item.href}
        aria-current={active ? "page" : undefined}
        className={cn(
          "flex items-center gap-3 rounded-[var(--radius-control)] px-3 py-2 text-sm transition-colors duration-[var(--motion-150)]",
          active
            ? "bg-bone font-semibold text-walnut"
            : "text-muted hover:bg-bone/60 hover:text-walnut",
        )}
      >
        <Icon aria-hidden className="size-4" />
        {item.label}
      </Link>
    );
  }

  return (
    <Link
      href={item.href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex flex-col items-center gap-1 px-1 py-2 text-[0.7rem] leading-none",
        active ? "font-semibold text-walnut" : "text-muted",
      )}
    >
      <Icon aria-hidden className="size-5" />
      {item.label}
    </Link>
  );
}
