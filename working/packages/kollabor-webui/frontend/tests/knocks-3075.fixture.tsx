import React from "react";
import { createRoot } from "react-dom/client";

import { EngineApi, type AgentNetwork, type Session } from "../src/api";
import { KnockCard } from "../src/components/shell/KnockCard";
import { SessionPanel, type SessionView } from "../src/components/shell/SessionPanel";
import { knockNotice } from "../src/knock-notice";
import { requestKnocksOpen } from "../src/knocks-card";
import "../src/styles.css";

const session: Session = {
  session_id: "knocks-proof-session",
  name: "Knocks proof",
  workspace: "/knocks-proof",
  identity: "lapis",
  agent: "coder",
  profile: "default",
  approval_mode: "ask",
};

const network: AgentNetwork = {
  device: "local-device",
  remote: [],
  networks: [
    {
      id: "knocks-proof-network",
      name: "Knocks proof",
      devices: [],
      folder: session.workspace,
      knocks: { ringing: ["friend-laptop"], missed: 0, notices: [] },
    },
  ],
};

function Fixture() {
  const api = React.useMemo(() => new EngineApi(window.location.origin), []);
  const [view, setView] = React.useState<SessionView>("chat");
  const [sheetOpen, setSheetOpen] = React.useState(false);
  const notice = knockNotice(network);

  return (
    <main className="flex min-h-screen flex-col bg-background text-foreground">
      <header className="mx-auto flex w-full max-w-6xl flex-col gap-4 p-4">
        <h1 className="text-lg font-semibold">Knocks proof session</h1>
        {notice ? (
          <KnockCard
            notice={notice}
            onOpen={() => requestKnocksOpen(session.session_id)}
            onDismiss={() => undefined}
          />
        ) : null}
      </header>
      <div className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 gap-4 px-4 pb-4">
        <section className="flex min-h-96 min-w-0 flex-1 flex-col justify-center rounded-xl bg-card p-6 text-card-foreground">
          <h2 className="text-base font-semibold">Chat</h2>
          <p className="text-muted-foreground mt-2 text-sm">A knock is waiting for this folder.</p>
        </section>
        <SessionPanel
          api={api}
          session={session}
          profiles={[{ name: "default", provider: "test", model: "fixture-model" }]}
          pool={[]}
          onStatus={() => undefined}
          onSessionUpdated={() => undefined}
          onOpenSettings={() => undefined}
          onHistoryCleared={async () => undefined}
          view={view}
          onViewChange={setView}
          sheetOpen={sheetOpen}
          onSheetOpenChange={setSheetOpen}
          knocks={{ ringing: 1, missed: 0 }}
        />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Fixture />);
