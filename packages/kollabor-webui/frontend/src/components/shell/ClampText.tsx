import { useLayoutEffect, useRef, useState } from "react";
import { HoverCard as HoverCardPrimitive } from "radix-ui";

import { useHoverCardOpenChange } from "@/components/shell/useHoverCardOpenChange";
import { KnockFilled } from "@/components/shell/KnockIcon";
import { cn } from "@/lib/utils";

/**
 * Text cut at `lines` lines with an ellipsis (#3075). When something is cut off, hovering shows the whole text
 * in the app's hover card, which stays open under the pointer and scrolls; a tap opens it in place on touch
 * screens, where there is no hover.
 */
export function ClampText({ text, title, lines = 3, className }: { text: string; title: string; lines?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [cut, setCut] = useState(false);
  const [open, setOpen] = useState(false);
  const [hover, setHover] = useState(false);
  const onHoverChange = useHoverCardOpenChange(setHover);
  // The hover card always wraps the text and only opening it depends on the cut: wrapping it once something is cut
  // would remount the text, and the old observer would then measure the detached copy and unwrap it again.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      if (el.isConnected) setCut(el.scrollHeight > el.clientHeight + 1);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(el);
    return () => observer?.disconnect();
  }, [text, lines]);
  const body = (
    <div
      ref={ref}
      data-full-text={text}
      tabIndex={cut && !open ? 0 : undefined} // focus opens the hover card, so a keyboard reads the rest too
      onClick={() => {
        if (window.matchMedia("(pointer: coarse)").matches && (cut || open)) setOpen((value) => !value);
      }}
      className={cn("text-muted-foreground text-[11px] leading-snug break-words whitespace-pre-line", className)}
      style={open ? undefined : { display: "-webkit-box", WebkitLineClamp: lines, WebkitBoxOrient: "vertical", overflow: "hidden" }}
    >
      {text}
    </div>
  );
  return (
    <HoverCardPrimitive.Root openDelay={220} closeDelay={120} open={cut && !open && hover} onOpenChange={onHoverChange}>
      <HoverCardPrimitive.Trigger asChild>{body}</HoverCardPrimitive.Trigger>
      <HoverCardPrimitive.Portal>
        <HoverCardPrimitive.Content
          side="left"
          align="start"
          sideOffset={10}
          collisionPadding={12}
          className="bg-sidebar text-sidebar-foreground shadow-2xl data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 z-50 max-h-[60vh] w-96 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-xl p-4 outline-hidden"
        >
          <span className="mb-1.5 flex items-center gap-2">
            <KnockFilled className="text-highlight size-4 shrink-0" />
            <span className="text-sm font-bold tracking-tight">{title}</span>
          </span>
          <span className="text-foreground/90 block text-xs leading-relaxed break-words whitespace-pre-wrap">{text}</span>
        </HoverCardPrimitive.Content>
      </HoverCardPrimitive.Portal>
    </HoverCardPrimitive.Root>
  );
}
