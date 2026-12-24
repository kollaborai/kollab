import type { ReactNode } from "react";
import {
  AssistantRuntimeProvider, ComposerPrimitive, useAuiState, useExternalStoreRuntime,
  type ThreadMessage,
} from "@assistant-ui/react";
import { messageText } from "@/chat-runtime";
import type { InputRequest } from "@/chat-stream";
import { ComposerDock, ComposerSend, ComposerStop, composerStyle } from "@/components/assistant-ui/thread";
import { stripLeadingImageTokens } from "@/composer-restore";
import { imageAttachmentAdapter, toInputAttachments } from "@/image-attachment";

const emptyThread: ThreadMessage[] = [];

type RoomFormProps = {
  ready: boolean;
  images: boolean;
  leading: ReactNode;
  onStop?: () => void;
};

function RoomForm({ ready, images, leading, onStop }: RoomFormProps) {
  const draft = useAuiState((s) => s.composer.text);
  const count = useAuiState((s) => s.composer.attachments.length);
  const text = stripLeadingImageTokens(draft, count).text.trim();
  const warning = text.startsWith("/") ? "Use a direct chat for slash commands."
    : count && !images ? "Both agents need image support. Remove the image to send text." : "";
  const disabled = !ready || !!warning || !(text || count);
  return <ComposerPrimitive.Root
    className="aui-composer-root group/composer relative flex min-w-0 flex-1 flex-col"
    data-mode={onStop ? "stop" : "send"} style={composerStyle}
    onSubmit={(event) => { if (disabled) event.preventDefault(); }}
  >
    <ComposerDock leading={leading} label="Message Both Agents" placeholder="Message both agents…"
      attachmentsEnabled={images}
      notice={warning && <p role="status" className="text-muted-foreground px-1 text-xs">{warning}</p>}>
      <div className="aui-composer-slot relative size-9 shrink-0 pointer-coarse:size-11">
        {onStop ? <ComposerStop room onStop={onStop} /> : <ComposerSend label="Send" disabled={disabled} />}
      </div>
    </ComposerDock>
  </ComposerPrimitive.Root>;
}

/** Share the solo controls, never the solo draft or its active session. */
export function RoomComposer({ onSend, ...props }: RoomFormProps & {
  onSend: (text: string, attachments: InputRequest["attachments"]) => void;
}) {
  const runtime = useExternalStoreRuntime({
    messages: emptyThread,
    adapters: { attachments: imageAttachmentAdapter },
    onNew: async (message) => {
      const attachments = toInputAttachments(message.attachments);
      const text = stripLeadingImageTokens(messageText(message), attachments?.length ?? 0).text.trim();
      if (props.ready && !text.startsWith("/") && (!attachments || props.images)) onSend(text, attachments);
    },
  });
  return <AssistantRuntimeProvider runtime={runtime}>
    <RoomForm {...props} />
  </AssistantRuntimeProvider>;
}
