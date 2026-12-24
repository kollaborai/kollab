"use client";

import {
  type CodeHeaderProps,
  MarkdownTextPrimitive,
  type MarkdownTextPrimitiveProps,
  unstable_memoizeMarkdownComponents as memoizeMarkdownComponents,
  useIsMarkdownCodeBlock,
} from "@assistant-ui/react-markdown";
import remarkGfm from "remark-gfm";
import { type FC, memo, useState } from "react";
import type { TextMessagePartProps } from "@assistant-ui/react";
import { TickCircleFilled, CopyFilled } from "@aliimam/icons";

import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { FileAnchor, FileLink, fileUrlTransform } from "@/components/code/file-links";
import { cn } from "@/lib/utils";
import { terminalDialectToMarkdown } from "@/utils/terminal-dialect";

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
  a: ({ className, ...props }) => (
    <FileAnchor
      target="_blank"
      rel="noopener noreferrer"
      className={cn(
        "aui-md-a text-highlight hover:text-highlight/80 underline decoration-highlight/40 underline-offset-2 transition-colors",
        className,
      )}
      {...props}
    />
  ),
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
