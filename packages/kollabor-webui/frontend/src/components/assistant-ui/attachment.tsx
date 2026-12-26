"use client";

import { MetaballLoader } from "@/components/ui/metaball-loader";

import {
  type PropsWithChildren,
  useEffect,
  useRef,
  useState,
  type FC,
} from "react";
import { CameraFilled, CloseCircleFilled, GalleryFilled, Paperclip2Filled, DocumentTextFilled, RefreshFilled, InfoCircleFilled } from "@aliimam/icons";
import {
  AttachmentPrimitive,
  ComposerPrimitive,
  MessagePrimitive,
  useAuiState,
  useAui,
} from "@assistant-ui/react";
import { useShallow } from "zustand/shallow";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Avatar,
  AvatarImage,
  AvatarFallback,
} from "@/components/ui/avatar";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { cn } from "@/lib/utils";
import { detectStorePlatform } from "@/phonelink/version-gate";
import { synchronizeComposerImageTokens } from "./managed-tokens";
import { useAuthenticatedImage } from "@/components/media/media-view";

const useFileSrc = (file: File | undefined) => {
  const [src, setSrc] = useState<string | undefined>(undefined);

  useEffect(() => {
    if (!file) {
      setSrc(undefined);
      return;
    }

    const objectUrl = URL.createObjectURL(file);
    setSrc(objectUrl);

    return () => {
      URL.revokeObjectURL(objectUrl);
    };
  }, [file]);

  return src;
};

const useAttachmentSrc = () => {
  const { file, src } = useAuiState(
    useShallow((s): { file?: File; src?: string } => {
      if (s.attachment.type !== "image") return {};
      if (s.attachment.file) return { file: s.attachment.file };
      const src = s.attachment.content?.filter((c) => c.type === "image")[0]
        ?.image;
      if (!src) return {};
      return { src };
    }),
  );

  const protectedSrc = useAuthenticatedImage(src?.startsWith("/") ? src : null);
  return useFileSrc(file) ?? (src?.startsWith("/") ? protectedSrc ?? undefined : src);
};

type AttachmentPreviewProps = {
  src: string;
};

const AttachmentPreview: FC<AttachmentPreviewProps> = ({ src }) => {
  const [isLoaded, setIsLoaded] = useState(false);
  return (
    <img
      src={src}
      alt="Attachment preview"
      className={cn(
        "block h-auto max-h-[80vh] w-auto max-w-full rounded-sm object-contain transition-opacity duration-300 motion-reduce:transition-none",
        isLoaded
          ? "aui-attachment-preview-image-loaded opacity-100"
          : "aui-attachment-preview-image-loading opacity-0",
      )}
      onLoad={() => setIsLoaded(true)}
    />
  );
};

const AttachmentPreviewDialog: FC<PropsWithChildren> = ({ children }) => {
  const src = useAttachmentSrc();

  if (!src) return children;

  return (
    <Dialog>
      <DialogTrigger
        className="aui-attachment-preview-trigger cursor-zoom-in"
        asChild
      >
        {children}
      </DialogTrigger>
      <DialogContent className="aui-attachment-preview-dialog-content [&>button]:bg-foreground/60 [&>button]:hover:bg-foreground/80 [&_svg]:text-background p-2 sm:max-w-[min(48rem,var(--dialog-room))] [&>button]:rounded-full [&>button]:p-1 [&>button]:opacity-100 [&>button]:ring-0!">
        <DialogTitle className="aui-sr-only sr-only">
          Image Attachment Preview
        </DialogTitle>
        <div className="aui-attachment-preview bg-background relative mx-auto flex max-h-[80dvh] w-full items-center justify-center overflow-hidden rounded-sm">
          <AttachmentPreview src={src} />
        </div>
      </DialogContent>
    </Dialog>
  );
};

const AttachmentThumb: FC = () => {
  const src = useAttachmentSrc();

  return (
    <Avatar className="aui-attachment-tile-avatar h-full w-full rounded-none">
      <AvatarImage
        src={src}
        alt="Attachment preview"
        className="aui-attachment-tile-image object-cover"
      />
      <AvatarFallback>
        <DocumentTextFilled className="aui-attachment-tile-fallback-icon text-muted-foreground/80 size-6 stroke-[1.5]" />
      </AvatarFallback>
    </Avatar>
  );
};

const AttachmentUI: FC<{ disabled?: boolean }> = ({ disabled = false }) => {
  const aui = useAui();
  const isComposer = aui.attachment.source !== "message";

  const isImage = useAuiState((s) => s.attachment.type === "image");
  const typeLabel = useAuiState((s) => {
    const type = s.attachment.type;
    switch (type) {
      case "image":
        return "Image";
      case "document":
        return "Document";
      case "file":
        return "File";
      default:
        return type;
    }
  });

  const uploadState = useAuiState((s) =>
    s.attachment.status.type === "running"
      ? "uploading"
      : s.attachment.status.type === "incomplete" &&
          s.attachment.status.reason === "error"
        ? "error"
        : undefined,
  );
  const isUploading = uploadState === "uploading";
  const isError = uploadState === "error";

  const errorMessage = useAuiState((s) =>
    s.attachment.status.type === "incomplete" &&
    s.attachment.status.reason === "error"
      ? (s.attachment.status.message ?? "Upload failed")
      : undefined,
  );

  return (
    <Tooltip>
      <AttachmentPrimitive.Root
        className={cn(
          "aui-attachment-root relative",
          isComposer &&
            "animate-in fade-in-0 zoom-in-95 duration-200 motion-reduce:animate-none",
          isImage &&
            !isComposer &&
            "aui-attachment-root-message only:*:first:size-24",
        )}
      >
        <AttachmentPreviewDialog>
          <TooltipTrigger asChild>
            <div
              className={cn(
                "aui-attachment-tile bg-muted hover:after:bg-foreground/10 focus-visible:ring-ring/50 relative size-14 cursor-pointer overflow-hidden rounded-[calc(var(--composer-radius)-var(--composer-padding))] transition-transform outline-none after:pointer-events-none after:absolute after:inset-0 after:rounded-[inherit] after:transition-colors focus-visible:ring-3 active:scale-[0.96] motion-reduce:transition-none",
                isError &&
                  "after:bg-destructive/25",
              )}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  e.currentTarget.click();
                } else if (e.key === " ") {
                  e.preventDefault();
                }
              }}
              onKeyUp={(e) => {
                if (e.key === " ") e.currentTarget.click();
              }}
              aria-label={`${typeLabel} attachment${
                isError ? ", upload failed" : isUploading ? ", uploading" : ""
              }`}
            >
              <AttachmentThumb />
              {isUploading && (
                <div
                  aria-hidden="true"
                  className="aui-attachment-tile-uploading bg-background/60 animate-in fade-in-0 absolute inset-0 flex items-center justify-center backdrop-blur-[2px] motion-reduce:animate-none"
                >
                  <MetaballLoader size={16} className="text-muted-foreground" aria-hidden="true" />
                </div>
              )}
              {isError && (
                <div
                  aria-hidden="true"
                  className="aui-attachment-tile-error bg-background/70 animate-in fade-in-0 absolute inset-0 flex items-center justify-center backdrop-blur-[2px] motion-reduce:animate-none"
                >
                  <InfoCircleFilled className="text-destructive size-4" />
                </div>
              )}
            </div>
          </TooltipTrigger>
        </AttachmentPreviewDialog>
        {isComposer && <AttachmentRemove disabled={disabled} />}
      </AttachmentPrimitive.Root>
      <TooltipContent side="top">
        <AttachmentPrimitive.Name />
        {errorMessage && (
          <p className="aui-attachment-error-message">{errorMessage}</p>
        )}
      </TooltipContent>
    </Tooltip>
  );
};

const AttachmentRemove: FC<{ disabled?: boolean }> = ({ disabled = false }) => {
  return (
    <AttachmentPrimitive.Remove asChild>
      <TooltipIconButton
        tooltip="Remove file"
        disabled={disabled}
        className="aui-attachment-tile-remove absolute end-1 top-1 size-5 rounded-full bg-black/50! text-white backdrop-blur-sm after:absolute after:-inset-1.5 pointer-coarse:size-5 pointer-coarse:after:-inset-3 hover:bg-black/70! hover:text-white! active:scale-[0.96] motion-reduce:transition-none"
        side="top"
      >
        <CloseCircleFilled className="aui-attachment-remove-icon size-3 stroke-[2.5]" />
      </TooltipIconButton>
    </AttachmentPrimitive.Remove>
  );
};

export const UserMessageAttachments: FC = () => {
  return (
    <div className="aui-user-message-attachments-end col-span-full col-start-1 row-start-1 flex w-full flex-row justify-end gap-2">
      <MessagePrimitive.Attachments>
        {() => <AttachmentUI />}
      </MessagePrimitive.Attachments>
    </div>
  );
};

const ComposerImageTokenSynchronizer: FC<{
  draftRestoreSnapshot: { key: string | null; text: string } | null;
}> = ({ draftRestoreSnapshot }) => {
  const aui = useAui();
  const imageAttachmentKey = useAuiState(
    useShallow((s) =>
      s.composer.attachments
        .filter((attachment) => attachment.type === "image")
        .map((attachment) => attachment.id)
        .join("\u0000"),
    ),
  );
  const composerText = useAuiState((s) => s.composer.text);
  const previousImageAttachmentKey = useRef(imageAttachmentKey);
  const lastRestoredDraft = useRef<{ key: string | null; text: string } | null>(null);

  // Attachment changes own token changes; ordinary text edits do not.
  useEffect(() => {
    if (previousImageAttachmentKey.current === imageAttachmentKey) return;
    previousImageAttachmentKey.current = imageAttachmentKey;
    const imageIds = imageAttachmentKey ? imageAttachmentKey.split("\u0000") : [];
    const text = aui.composer.getState().text;
    const nextText = synchronizeComposerImageTokens(text, imageIds.length);
    if (nextText !== text) aui.composer.setText(nextText);
  }, [aui, imageAttachmentKey]);

  // The runtime can publish its own restored copy after the parent stripped
  // stale tokens. Only normalize that exact saved snapshot, once per draft.
  useEffect(() => {
    if (!draftRestoreSnapshot || composerText !== draftRestoreSnapshot.text) return;
    if (
      lastRestoredDraft.current?.key === draftRestoreSnapshot.key &&
      lastRestoredDraft.current.text === draftRestoreSnapshot.text
    ) {
      return;
    }
    lastRestoredDraft.current = draftRestoreSnapshot;
    const imageIds = imageAttachmentKey ? imageAttachmentKey.split("\u0000") : [];
    const text = aui.composer.getState().text;
    const nextText = synchronizeComposerImageTokens(text, imageIds.length);
    if (nextText !== text) aui.composer.setText(nextText);
  }, [aui, composerText, draftRestoreSnapshot, imageAttachmentKey]);

  return null;
};

export const ComposerAttachments: FC<{
  draftRestoreSnapshot: { key: string | null; text: string } | null;
  disabled?: boolean;
}> = ({ draftRestoreSnapshot, disabled = false }) => {
  return (
    <>
      <ComposerImageTokenSynchronizer draftRestoreSnapshot={draftRestoreSnapshot} />
      <div className="aui-composer-attachments flex w-full flex-row items-center gap-2 overflow-x-auto empty:hidden">
        <ComposerPrimitive.Attachments>
          {() => <AttachmentUI disabled={disabled} />}
        </ComposerPrimitive.Attachments>
      </div>
    </>
  );
};

export const ComposerAddAttachment: FC<{ disabled?: boolean }> = ({ disabled = false }) => {
  const aui = useAui();
  const paperclip = (
    <TooltipIconButton
      tooltip="Add Attachment"
      side="top"
      variant="ghost"
      size="icon"
      className="aui-composer-add-attachment hover:bg-muted-foreground/15 dark:hover:bg-muted-foreground/30 size-9 shrink-0 rounded-full p-1 text-xs font-semibold active:scale-[0.96] motion-reduce:transition-none"
      aria-label="Add Attachment"
      disabled={disabled}
    >
      <Paperclip2Filled className="aui-attachment-add-icon size-5 stroke-[1.5px]" />
    </TooltipIconButton>
  );
  // The iPhone and every browser have the camera in their own picker. The one of the Android app has not (#3533).
  if (!__KOLLAB_STORE_BUILD__ || detectStorePlatform(navigator.userAgent) !== "android")
    return <ComposerPrimitive.AddAttachment asChild>{paperclip}</ComposerPrimitive.AddAttachment>;

  const takePhoto = () => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*";
    input.setAttribute("capture", "environment");
    input.hidden = true;
    input.onchange = () => {
      input.remove();
      if (input.files?.[0]) void aui.composer.addAttachment(input.files[0]).catch(() => undefined); // the message box says why
    };
    input.oncancel = () => input.remove();
    document.body.append(input);
    input.click();
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{paperclip}</DropdownMenuTrigger>
      {/* The focus would come back to the paperclip and open its hover text over the photo. */}
      <DropdownMenuContent side="top" align="start" onCloseAutoFocus={(event) => event.preventDefault()}>
        <ComposerPrimitive.AddAttachment asChild>
          <DropdownMenuItem className="min-h-11"><GalleryFilled />Photo Library</DropdownMenuItem>
        </ComposerPrimitive.AddAttachment>
        <DropdownMenuItem className="min-h-11" onSelect={takePhoto}><CameraFilled />Take Photo</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
};
