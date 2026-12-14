import type { Metadata } from "next";

export const metadata: Metadata = { title: "Memory" };

export default function MemoryPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 tabIndex={-1} className="text-[2.25rem] leading-tight outline-none">
        Memory
      </h1>
      <p className="max-w-[68ch] text-sm text-muted">
        This screen arrives in a later stage of the frontend work.
      </p>
    </div>
  );
}
