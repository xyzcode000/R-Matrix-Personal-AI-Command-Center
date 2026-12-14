import { Skeleton } from "@/components/ui/feedback";

export default function DocumentsLoading() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton lines={1} className="w-48" />
      <div className="h-24 rounded-[var(--radius-panel)] border border-line" />
      <Skeleton lines={5} />
    </div>
  );
}
