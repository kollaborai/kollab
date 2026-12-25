// Run: npx vitest run tests/failed-tool-reason-3305.test.tsx
import { renderToStaticMarkup } from "react-dom/server";
// @ts-expect-error jsdom is a test runtime dependency without bundled declarations.
import { JSDOM } from "jsdom";
import { describe, expect, it } from "vitest";

import { ToolFallback, ToolFallbackResult, toolErrorLine } from "../src/components/assistant-ui/tool-fallback";
import { askedForOk } from "../src/utils/tool-summary";

const REASON = "this agent does not have access to the task-approve tool.";
const LIVE = `[task_approve] ${REASON}`;
const RELOADED = `[task_approve] ERROR: [task_approve] ${REASON}`;

const card = (result: unknown) =>
  new JSDOM(
    renderToStaticMarkup(
      <ToolFallback
        type="tool-call"
        toolCallId="task_approve_0"
        toolName="task_approve"
        args={{}}
        argsText="{}"
        result={result}
        isError
        status={{ type: "complete" }}
        addResult={async () => undefined}
        resume={() => undefined}
        respondToApproval={async () => undefined}
      />,
    ),
  ).window.document;

describe("a failed tool call says why (#3305)", () => {
  it.each([["live", LIVE], ["after a reload", RELOADED]])("shows the reason %s", (_when, result) => {
    expect(card(result).querySelector('[data-slot="tool-fallback-trigger-error"]')?.textContent).toBe(REASON);
    expect(renderToStaticMarkup(<ToolFallbackResult result={result} isError />)).toContain(`>${REASON}</pre>`);
  });

  it.each(["", "Error: ", "[terminal] ERROR: "])("draws no empty box for %j", (result) => {
    expect(renderToStaticMarkup(<ToolFallbackResult result={result} isError />)).toBe("");
    expect(toolErrorLine(result)).toBe("Tool call failed");
  });

  it("keeps a bracketed error code that is part of the message", () => {
    expect(toolErrorLine("[read] ERROR: [Errno 2] No such file or directory")).toBe("[Errno 2] No such file or directory");
  });

  it("still sees a call that asked for an OK after a reload", () => {
    expect(askedForOk(toolErrorLine("[terminal] ERROR: Not run yet: this needs the user's OK."))).toBe(true);
  });
});
