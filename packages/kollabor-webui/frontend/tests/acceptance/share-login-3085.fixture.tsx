import { createRoot } from "react-dom/client";
import "../../src/styles.css";
import { PanelHost } from "@/components/panels/PanelHost";
import type { EngineApi, PanelPicker, Session } from "@/api";

type PanelActionCall = {
  sessionId: string;
  panel: string;
  action: string;
  payload: Record<string, unknown>;
};

declare global {
  interface Window {
    __shareLogin3085Proof: { calls: PanelActionCall[] };
  }
}

const proof = { calls: [] as PanelActionCall[] };
window.__shareLogin3085Proof = proof;
let shared = false;

function connectedPanel(): PanelPicker {
  const loginWithout = shared ? ["phone"] : ["server", "phone"];
  return {
    panel: "connect",
    kind: "picker",
    title: "Network",
    summary: [
      { label: "Network", value: "Studio" },
      { label: "Login", value: shared ? "ChatGPT (shared)" : "ChatGPT, this computer only" },
      { label: "Connection", value: "Connected" },
    ],
    rows: [],
    row_actions: [
      { id: "accept", label: "Accept", payload_key: "enrollment_id" },
      { id: "share", label: "Accept and Share ChatGPT Login", payload_key: "enrollment_id" },
      { id: "reject", label: "Reject", confirm: true, payload_key: "enrollment_id" },
    ],
    toolbar_actions: [{ id: "halt", label: "Halt and Resume" }],
    controls: [
      {
        path: "level",
        type: "dropdown",
        label: "Trust",
        value: "open",
        options: ["open", "agents", "manual"],
        editable: true,
      },
      {
        path: "name",
        type: "text_input",
        label: "This Device's Name",
        value: "studio-host",
        editable: true,
      },
      ...(loginWithout.length
        ? [{
            path: "share_login",
            type: "dropdown" as const,
            label: "Share ChatGPT Login",
            value: "",
            options: loginWithout,
            placeholder: "Choose a device",
            help: "The device you pick can use your ChatGPT plan, now and after you sign in again.",
            editable: true,
          }]
        : []),
    ],
  };
}

const api = {
  getPanel: async (_sessionId: string, name: string) => {
    if (name !== "connect") throw new Error(`Unexpected panel request: ${name}`);
    return connectedPanel();
  },
  panelAction: async (
    sessionId: string,
    name: string,
    action: string,
    payload: Record<string, unknown>,
  ) => {
    proof.calls.push({ sessionId, panel: name, action, payload });
    if (name === "connect" && action === "share_login" && payload.share_login === "server") {
      shared = true;
      return {
        ok: true,
        message: "ChatGPT login shared with server",
        panel: connectedPanel(),
      };
    }
    return { ok: false, message: "Unexpected network action" };
  },
};

createRoot(document.querySelector("#root")!).render(
  <PanelHost
    api={api as unknown as EngineApi}
    session={{ session_id: "share-login-proof", workspace: "/work" } as Session}
    profiles={[]}
    open
    onOpenChange={() => {}}
    tab="network"
    onTabChange={() => {}}
    intent={null}
    onChanged={() => {}}
    onSessionUpdated={() => {}}
  />,
);
