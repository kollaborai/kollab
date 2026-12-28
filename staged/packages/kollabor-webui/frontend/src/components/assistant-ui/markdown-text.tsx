"use client";

import {
  type CodeHeaderProps,
  MarkdownTextPrimitive,
  type MarkdownTextPrimitiveProps,
  unstable_memoizeMarkdownComponents as memoizeMarkdownComponents,
  useIsMarkdownCodeBlock,
} from "@assistant-ui/react-markdown";
import remarkGfm from "remark-gfm";
import { createContext, useContext, type ComponentProps, type FC, memo, useRef, useState } from "react";
import type { TextMessagePartProps } from "@assistant-ui/react";
import { TickCircleFilled, CopyFilled } from "@aliimam/icons";

import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { FileAnchor, FileLink, fileUrlTransform } from "@/components/code/file-links";
import { cn } from "@/lib/utils";
import { terminalDialectToMarkdown } from "@/utils/terminal-dialect";
import { inPhoneApp } from "@/utils/page-route";
import { copyText } from "@/phonelink/copy-link";
import { engineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

export type MarkdownTextProps = Pick<
  MarkdownTextPrimitiveProps,
  "components" | "defer" | "preprocess" | "smooth"
> &
  Partial<TextMessagePartProps>;

const MarkdownTextImpl = ({
  components = defaultComponents,
  defer = true,
  preprocess = terminalDialectToMarkdown,
  smooth,
}: MarkdownTextProps) => {
  return (
    <MarkdownTextPrimitive
      remarkPlugins={[remarkGfm]}
      preprocess={preprocess}
      urlTransform={fileUrlTransform}
      className="aui-md"
      components={components}
      defer={defer}
      smooth={smooth}
    />
  );
};

export const MarkdownText = memo(MarkdownTextImpl);

const CodeHeader: FC<CodeHeaderProps> = ({ language, code }) => {
  const { isCopied, copyToClipboard } = useCopyToClipboard();
  const onCopy = () => {
    if (!code || isCopied) return;
    copyToClipboard(code);
  };

  return (
    <div className="aui-code-header-root bg-muted/70 dark:bg-popover/70 mt-3.5 flex items-center justify-between rounded-t-lg px-3.5 py-1.5 text-xs">
      <span className="aui-code-header-language text-muted-foreground font-mono text-[0.7rem] font-medium lowercase">
        {language || "code"}
      </span>
      <TooltipIconButton
        tooltip={isCopied ? "Copied" : "Copy"}
        onClick={onCopy}
        className={cn(
          "text-muted-foreground hover:text-foreground",
          isCopied && "text-highlight hover:text-highlight",
        )}
      >
        {!isCopied && (
          <CopyFilled className="animate-in zoom-in-75 fade-in duration-150" />
        )}
        {isCopied && (
          <TickCircleFilled className="animate-in zoom-in-50 fade-in duration-200 ease-out" />
        )}
      </TooltipIconButton>
    </div>
  );
};

const useCopyToClipboard = ({
  copiedDuration = 3000,
}: {
  copiedDuration?: number;
} = {}) => {
  const [isCopied, setIsCopied] = useState<boolean>(false);

  const copyToClipboard = (value: string) => {
    if (!value || typeof navigator === "undefined" || !navigator.clipboard) {
      return;
    }

    navigator.clipboard.writeText(value).then(
      () => {
        setIsCopied(true);
        setTimeout(() => setIsCopied(false), copiedDuration);
      },
      () => {},
    );
  };

  return { isCopied, copyToClipboard };
};

export const ComputerLinkContext = createContext(false);

function isComputerAddress(href: string): boolean {
  try {
    const url = new URL(href);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return false;
    const host = url.hostname.toLowerCase();
    return host === "localhost" || host.endsWith(".localhost") || host === "0.0.0.0" ||
      host === "[::]" || host === "[::1]" || /^127(?:\.\d{1,3}){3}$/.test(host);
  } catch { return false; }
}

function ComputerLink({ className, href, onClick, ...props }: ComponentProps<"a">) {
  const remote = useContext(ComputerLinkContext);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(false);
  const [notice, setNotice] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [pending, setPending] = useState(false);
  const pendingRef = useRef(false);
  const local = typeof window !== "undefined" && inPhoneApp(window.location.pathname) && !!href && isComputerAddress(href);
  async function openComputer() {
    if (!href || pendingRef.current) return;
    pendingRef.current = true;
    setPending(true);
    setError(false);
    try {
      await engineApi.request("/open-on-computer", { method: "POST", body: JSON.stringify({ url: href }) });
      setOpen(false);
      setNotice(true);
    } catch { setError(true); } finally { pendingRef.current = false; setPending(false); }
  }
  return <>
    <FileAnchor target="_blank" rel="noopener noreferrer" className={cn("aui-md-a text-highlight hover:text-highlight/80 underline decoration-highlight/40 underline-offset-2 transition-colors", className)} href={href} onClick={(event) => {
      onClick?.(event);
      if (local && !event.defaultPrevented) { event.preventDefault(); setError(false); setCopyFailed(false); setNotice(false); setOpen(true); }
    }} {...props} />
    {notice && <span role="status">Opened on your computer.</span>}
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent>
        <DialogHeader><DialogTitle>This address runs on your computer</DialogTitle><DialogDescription className="break-all">{href}</DialogDescription></DialogHeader>
        {error && <p role="alert">Your computer could not open this address.</p>}
        {copyFailed && <p role="alert">The link could not be copied.</p>}
        <DialogFooter>
          {!remote && <Button type="button" disabled={pending} onClick={() => void openComputer()}>Open on Computer</Button>}
          <Button type="button" variant="secondary" onClick={() => { if (href) void copyText(navigator.clipboard, href).then((copied) => setCopyFailed(!copied)); }}>Copy Link</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </>;
}

export const defaultComponents = memoizeMarkdownComponents({
  h1: ({ className, ...props }) => (
    <h1
      className={cn(
        "aui-md-h1 mt-5 mb-2 scroll-m-20 text-xl font-semibold tracking-tight text-balance first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  h2: ({ className, ...props }) => (
    <h2
      className={cn(
        "aui-md-h2 mt-5 mb-2 scroll-m-20 text-lg font-semibold tracking-tight text-balance first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  h3: ({ className, ...props }) => (
    <h3
      className={cn(
        "aui-md-h3 mt-4 mb-1.5 scroll-m-20 text-base font-semibold tracking-tight text-balance first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  h4: ({ className, ...props }) => (
    <h4
      className={cn(
        "aui-md-h4 mt-3.5 mb-1 scroll-m-20 text-base font-medium first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  h5: ({ className, ...props }) => (
    <h5
      className={cn(
        "aui-md-h5 mt-3 mb-1 text-sm font-semibold first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  h6: ({ className, ...props }) => (
    <h6
      className={cn(
        "aui-md-h6 mt-3 mb-1 text-sm font-medium first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  p: ({ className, ...props }) => (
    <p
      className={cn(
        "aui-md-p my-2.5 leading-[1.6] text-pretty whitespace-pre-wrap first:mt-0 last:mb-0",
        className,
      )}
      {...props}
    />
  ),
  a: ComputerLink,
  blockquote: ({ className, ...props }) => (
    <blockquote
      className={cn(
        "aui-md-blockquote bg-muted/50 dark:bg-card/70 text-muted-foreground my-3.5 rounded-lg px-4 py-2.5",
        className,
      )}
      {...props}
    />
  ),
  ul: ({ className, ...props }) => (
    <ul
      className={cn(
        "aui-md-ul marker:text-muted-foreground/70 my-2.5 ms-5 list-disc [&>li]:mt-1",
        // A checklist's icons replace the bullets.
        "[&.contains-task-list]:ms-0 [&.contains-task-list]:list-none [&.contains-task-list>li]:flex [&.contains-task-list>li]:items-start [&.contains-task-list>li]:gap-2",
        className,
      )}
      {...props}
    />
  ),
  input: ({ className, type, checked, ...props }) =>
    type === "checkbox" ? (
      <span
        role="img"
        aria-label={checked ? "Done" : "Not done"}
        className={cn(
          "aui-md-checkbox mt-1 inline-flex size-3.5 shrink-0 items-center justify-center",
          checked ? "text-highlight" : "bg-foreground/25 rounded-[4px]",
          className,
        )}
      >
        {checked ? <TickCircleFilled className="size-3.5" aria-hidden="true" /> : null}
      </span>
    ) : (
      <input className={className} type={type} checked={checked} {...props} />
    ),
  ol: ({ className, ...props }) => (
    <ol
      className={cn(
        "aui-md-ol marker:text-muted-foreground/70 my-2.5 ms-5 list-decimal [&>li]:mt-1",
        className,
      )}
      {...props}
    />
  ),
  hr: ({ className, ...props }) => (
    <hr
      className={cn("aui-md-hr bg-foreground/10 my-5 h-px border-0", className)}
      {...props}
    />
  ),
  table: ({ className, ...props }) => (
    <div
      role="region"
      aria-label="Table"
      tabIndex={0}
      className="aui-md-table-wrap bg-muted/35 dark:bg-card/60 my-3.5 w-full max-w-full overflow-x-auto rounded-lg"
    >
      <table
        className={cn(
          "aui-md-table w-full border-separate border-spacing-0 text-[0.8125rem]",
          className,
        )}
        {...props}
      />
    </div>
  ),
  th: ({ className, ...props }) => (
    <th
      className={cn(
        "aui-md-th bg-muted/80 dark:bg-popover/60 text-muted-foreground px-3 py-2 text-start text-xs font-medium whitespace-nowrap [[align=center]]:text-center [[align=right]]:text-right",
        className,
      )}
      {...props}
    />
  ),
  td: ({ className, ...props }) => (
    <td
      className={cn(
        "aui-md-td px-3 py-2 text-start align-top [[align=center]]:text-center [[align=right]]:text-right",
        className,
      )}
      {...props}
    />
  ),
  tr: ({ className, ...props }) => (
    <tr
      className={cn(
        "aui-md-tr m-0 p-0 even:bg-muted/40 dark:even:bg-background/30",
        className,
      )}
      {...props}
    />
  ),
  li: ({ className, ...props }) => (
    <li
      className={cn("aui-md-li whitespace-normal leading-[1.6] [&>p:first-child]:mt-0 [&>p:last-child]:mb-0", className)}
      {...props}
    />
  ),
  strong: ({ className, ...props }) => (
    <strong
      className={cn("aui-md-strong font-semibold", className)}
      {...props}
    />
  ),
  sup: ({ className, ...props }) => (
    <sup
      className={cn("aui-md-sup [&>a]:text-xs [&>a]:no-underline", className)}
      {...props}
    />
  ),
  pre: ({ className, ...props }) => (
    <pre
      className={cn(
        "aui-md-pre bg-muted/45 dark:bg-card overflow-x-auto rounded-lg p-3.5 text-[0.8125rem] leading-relaxed",
        className,
      )}
      {...props}
    />
  ),
  code: function Code({ className, ...props }) {
    const isCodeBlock = useIsMarkdownCodeBlock();
    const code = (
      <code
        className={cn(
          !isCodeBlock &&
            "aui-md-inline-code bg-muted/80 dark:bg-card rounded-sm px-1.5 py-0.5 font-mono text-[0.84em] [td_&]:whitespace-nowrap",
          className,
        )}
        {...props}
      />
    );
    return isCodeBlock ? code : <FileLink name={props.children}>{code}</FileLink>;
  },
  CodeHeader,
});
