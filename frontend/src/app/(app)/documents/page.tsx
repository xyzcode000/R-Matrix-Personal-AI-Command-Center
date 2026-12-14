import type { Metadata } from "next";

export const metadata: Metadata = { title: "Documents" };

export default function DocumentsPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 tabIndex={-1} className="text-[2.25rem] leading-tight outline-none">
        Documents
      </h1>
      <p className="max-w-[68ch] text-sm text-muted">
        This screen is built in the next stage of the frontend work.
      </p>
    </div>
  );
}
