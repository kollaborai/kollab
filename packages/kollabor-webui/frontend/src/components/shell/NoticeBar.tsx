import { CloseCircleFilled } from "@aliimam/icons";
import type { ComponentProps, ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/**
 * One quiet line above the chat for something the person can act on: plain words, the action beside
 * them, and a way to dismiss it. Versions, build ids and error codes belong in `detail`, a hover
 * away, never in the line. `urgent` is for what needs reading now: it is announced at once and reads
 * in full contrast.
 */
export function NoticeBar({
  children,
  detail,
  details,
  urgent = false,
  actions,
  onDismiss,
}: {
  children: ReactNode;
  detail?: string;
  details?: ReactNode;
  urgent?: boolean;
  actions?: ReactNode;
  onDismiss?: () => void;
}) {
  const dismissButton = onDismiss ? (
    <Button
      type="button"
      variant="ghost"
      size="icon-xs"
      aria-label="Dismiss"
      className={cn("pointer-coarse:size-11", actions && "ml-auto")}
      onClick={onDismiss}
    >
      <CloseCircleFilled />
    </Button>
  ) : null;

  return (
    <div
      role={urgent ? "alert" : "status"}
      aria-live={urgent ? "assertive" : "polite"}
      title={detail}
      className="text-muted-foreground flex min-h-7 flex-wrap items-center gap-x-2 gap-y-1 border-b px-3 py-1 text-xs"
    >
      <span className={cn("min-w-0 flex-1", urgent && "text-foreground")}>{children}</span>
      {actions ? (
        <div className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 sm:w-auto">
          {actions}
          {details}
          {dismissButton}
        </div>
      ) : (
        <>
          {details}
          {dismissButton}
        </>
      )}
    </div>
  );
}

/** A notice's button: the way out of what the line says. */
export function NoticeAction({ className, ...props }: Omit<ComponentProps<typeof Button>, "variant" | "size">) {
  return <Button type="button" variant="outline" size="xs" className={cn("text-foreground pointer-coarse:min-h-11", className)} {...props} />;
}
