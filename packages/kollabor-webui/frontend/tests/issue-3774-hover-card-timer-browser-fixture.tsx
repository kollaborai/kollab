import { Fragment, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import { HoverCard as HoverCardPrimitive } from "radix-ui";

import { ClampText } from "@/components/shell/ClampText";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { useHoverCardOpenChange } from "@/components/shell/useHoverCardOpenChange";

function HookGuardProbe() {
  const [open, setOpen] = useState(false);
  const onOpenChange = useHoverCardOpenChange((next) => {
    const proof = globalThis as typeof globalThis & { __hoverCardTimerProofCallbackCount?: number };
    proof.__hoverCardTimerProofCallbackCount = (proof.__hoverCardTimerProofCallbackCount ?? 0) + 1;
    setOpen(next);
  });
  return createElement(
    HoverCardPrimitive.Root,
    { open, openDelay: 220, closeDelay: 120, onOpenChange },
    createElement(
      HoverCardPrimitive.Trigger,
      { asChild: true },
      createElement("button", { type: "button", "data-hook-guard-trigger": true }, "Hook guard probe"),
    ),
  );
}

export function mountHoverCardTimerFixture(kind: "menu" | "clamp", host: HTMLElement) {
  const root = createRoot(host);
  root.render(createElement(
    Fragment,
    null,
    kind === "menu"
      ? createElement(
          MenuHoverCard,
          { card: MENU_CARDS.help },
          createElement("button", { type: "button", "data-proof-trigger": true }, "Timer proof row"),
        )
      : createElement(ClampText, { text: "Timer proof row", title: "Timer proof" }),
    createElement(HookGuardProbe),
  ));
  return root;
}
