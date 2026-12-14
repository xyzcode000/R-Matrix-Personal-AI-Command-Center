"use client";

import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

import { cn } from "@/lib/cn";

const control =
  "w-full rounded-[var(--radius-control)] border border-line bg-bone/70 px-3 py-2 text-sm text-walnut placeholder:text-muted transition-colors duration-[var(--motion-150)] focus-visible:border-clay disabled:opacity-60";

export type FieldProps = {
  label: string;
  htmlFor?: string;
  hint?: string;
  error?: string;
  children: ReactNode;
  className?: string;
};

export function Field({ label, htmlFor, hint, error, children, className }: FieldProps) {
  const generated = useId();
  const id = htmlFor ?? generated;
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-sm font-semibold text-walnut">
        {label}
      </label>
      {children}
      {hint && !error ? (
        <p className="text-xs text-muted" id={`${id}-hint`}>
          {hint}
        </p>
      ) : null}
      {error ? (
        <p className="text-xs font-semibold text-clay" id={`${id}-error`} role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function TextInput({
  className,
  id,
  ...rest
}: InputHTMLAttributes<HTMLInputElement>) {
  return <input id={id} className={cn(control, className)} {...rest} />;
}

export function Textarea({
  className,
  id,
  ...rest
}: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea id={id} className={cn(control, "resize-y", className)} {...rest} />;
}

export type SelectOption = { value: string; label: string };

export function Select({
  className,
  id,
  options,
  placeholder,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & {
  options: SelectOption[];
  placeholder?: string;
}) {
  return (
    <select id={id} className={cn(control, "pr-8", className)} {...rest}>
      {placeholder ? <option value="">{placeholder}</option> : null}
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </select>
  );
}

export function Checkbox({
  className,
  id,
  label,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  const generated = useId();
  const inputId = id ?? generated;
  return (
    <span className="inline-flex items-center gap-2">
      <input
        id={inputId}
        type="checkbox"
        className={cn(
          "size-4 rounded-[4px] border border-line accent-[var(--color-clay)]",
          className,
        )}
        {...rest}
      />
      <label htmlFor={inputId} className="text-sm text-walnut">
        {label}
      </label>
    </span>
  );
}
