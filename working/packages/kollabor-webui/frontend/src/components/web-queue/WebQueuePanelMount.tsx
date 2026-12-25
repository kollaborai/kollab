import { useRef } from "react";
import { flushSync } from "react-dom";
import { useAui } from "@assistant-ui/react";
import { QueuePanel } from "./QueuePanel";

/** Connects the shared queue to the current thread's composer. */
export function WebQueuePanelMount({ canSendNow = true }: { canSendNow?: boolean }) {
  const aui = useAui();
  const panel = useRef<HTMLDivElement>(null);
  const edit = (text: string) => {
    const draft = aui.composer.getState().text;
    const next = draft ? `${draft}\n\n${text}` : text;
    flushSync(() => aui.composer.setText(next));
    const input = panel.current?.closest(".aui-thread-viewport-footer")?.querySelector<HTMLTextAreaElement>(
      'textarea[aria-label="Message input"]',
    );
    input?.focus();
    input?.setSelectionRange(next.length, next.length);
  };
  return <div ref={panel}><QueuePanel canSendNow={canSendNow} onEdit={edit} /></div>;
}
