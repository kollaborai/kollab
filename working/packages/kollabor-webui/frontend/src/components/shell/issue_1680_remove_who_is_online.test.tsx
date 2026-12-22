import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { EngineApi, Session } from "@/api";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SessionPanel } from "./SessionPanel";
import { getLearnTopic } from "@/learn/catalog";

const session = {
  session_id: "s1",
  name: "chat",
  identity: "lapis",
  workspace: "/work",
  approval_mode: "default",
} as Session;

function panel() {
  return renderToStaticMarkup(
    <TooltipProvider>
      <SessionPanel
        api={{} as EngineApi}
        session={session}
        profiles={[]}
        pool={[]}
        onStatus={() => {}}
        onSessionUpdated={() => {}}
        onOpenSettings={() => {}}
        onHistoryCleared={async () => {}}
        view="chat"
        onViewChange={() => {}}
        sheetOpen={false}
        onSheetOpenChange={() => {}}
      />
    </TooltipProvider>,
  );
}

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("issue #1680: online roster menu removal", () => {
  it("removes the roster entry, panel, and refresh action from session controls", () => {
    const shown = text(panel());
    expect(shown).not.toContain("Who Is Online");
    expect(shown).not.toContain("Refresh Agents");
  });

  it("keeps Hub messaging instructions discoverable in Learn", () => {
    const hubMessaging = getLearnTopic("hub-messaging");
    const instructions = hubMessaging.workflows.flatMap((workflow) => [
      ...workflow.steps.map((step) => step.action),
      ...(workflow.commands ?? []).map((command) => command.syntax),
    ]).join(" ");
    expect(instructions).toContain("/hub agents");
    expect(instructions).toContain("/hub msg <agent> <message>");
    expect(instructions).toContain("/hub broadcast <message>");
  });
});
