import { Skeleton } from "@/components/ui/feedback";

export default function ChatLoading() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton lines={1} className="w-32" />
      <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
        <Skeleton lines={6} />
        <Skeleton lines={8} />
      </div>
    </div>
  );
}
