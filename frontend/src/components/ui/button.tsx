"use client";

import { Loader2 } from "lucide-react";
import {
  forwardRef,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";

import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary" | "quiet";

const base =
  "inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] text-sm font-semibold transition-colors duration-[var(--motion-150)] ease-out disabled:cursor-not-allowed disabled:opacity-50";

const variants: Record<Variant, string> = {
  primary: "bg-clay text-bone px-4 py-2.5 hover:bg-[#67301a] active:bg-[#5b2a16]",
  secondary:
    "border border-line bg-transparent px-4 py-2.5 text-walnut hover:bg-bone/60",
  quiet:
    "px-1 py-1 text-clay underline decoration-line underline-offset-4 hover:decoration-clay",
};

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  /** Keeps the button the same width while it works. */
  loading?: boolean;
  children: ReactNode;
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "primary", loading = false, className, children, disabled, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={rest.type ?? "button"}
      aria-busy={loading || undefined}
      disabled={disabled || loading}
      className={cn(base, variants[variant], className)}
      {...rest}
    >
      {loading ? (
        <Loader2 aria-hidden className="size-4 animate-spin" />
      ) : null}
      <span>{children}</span>
    </button>
  );
});

export type IconButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  /** Required: an icon alone has no accessible name. */
  label: string;
  children: ReactNode;
  tone?: "light" | "dark";
};

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(
  function IconButton({ label, className, children, tone = "light", ...rest }, ref) {
    return (
      <button
        ref={ref}
        type="button"
        aria-label={label}
        title={label}
        className={cn(
          "inline-flex size-9 items-center justify-center rounded-[var(--radius-control)] transition-colors duration-[var(--motion-150)]",
          tone === "light"
            ? "text-walnut hover:bg-bone/70"
            : "text-on-dark hover:bg-white/10",
          className,
        )}
        {...rest}
      >
        {children}
      </button>
    );
  },
);
