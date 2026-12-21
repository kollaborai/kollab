import { CloseCircleFilled } from "@aliimam/icons";

import { Button } from "@/components/ui/button";
import type { KnockNotice } from "@/knock-notice";
import { cn } from "@/lib/utils";

/**
 * A knock on this device, just above the composer (#3037). A ringing knock is the one thing here that
 * expires on its own (five minutes), so it reads in full contrast with a pulsing dot and a filled
 * Answer button; a call's outcome or the missed count is a quieter row with the same place and shape.
 */
export function KnockCard({ notice, onOpen, onDismiss }: { notice: KnockNotice; onOpen: () => void; onDismiss: () => void }) {
  const ringing = notice.action === "Answer";
  return (
    <div
      data-slot="knock-notice"
      role={ringing ? "alert" : "status"}
      aria-live={ringing ? "assertive" : "polite"}
      className={cn(
        "bg-muted flex min-w-0 items-center gap-3 rounded-(--composer-radius) px-4 py-2 text-sm",
        ringing ? "text-foreground" : "text-muted-foreground",
      )}
    >
      {ringing ? (
        <span aria-hidden className="relative flex size-2.5 shrink-0">
          <span className="absolute inline-flex size-full rounded-full bg-[#78be21] opacity-75 motion-safe:animate-ping" />
          <span className="relative inline-flex size-2.5 rounded-full bg-[#78be21]" />
        </span>
      ) : null}
      <span className={cn("min-w-0 flex-1", ringing && "font-medium")}>{notice.text}</span>
      <Button type="button" size="sm" variant={ringing ? "default" : "outline"} className="pointer-coarse:min-h-11" onClick={onOpen}>
        {notice.action}
      </Button>
      <Button type="button" variant="ghost" size="icon-xs" aria-label="Dismiss" className="pointer-coarse:size-11" onClick={onDismiss}>
        <CloseCircleFilled />
      </Button>
    </div>
  );
}
