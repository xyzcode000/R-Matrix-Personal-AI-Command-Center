import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "R Matrix" };

// Stage G replaces this with the landing experience. Until then this page only
// offers the one honest action it can: enter the app.
export default function EntryPage() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-3xl flex-col justify-center gap-6 px-6">
      <h1 className="text-[clamp(2.75rem,7vw,6.5rem)] leading-[0.95]">R Matrix</h1>
      <p className="font-display text-2xl">Personal AI Command Center</p>
      <p className="max-w-[68ch] text-muted">
        Your documents, conversations, memory and projects, answered by one
        assistant that runs on your own machine.
      </p>
      <p>
        <Link
          href="/documents"
          className="inline-flex rounded-[var(--radius-control)] bg-clay px-5 py-3 text-sm font-semibold text-bone"
        >
          Enter R Matrix
        </Link>
      </p>
    </main>
  );
}
