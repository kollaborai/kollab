import { useState } from "react";
import { createRoot } from "react-dom/client";
import { EngineApi } from "../src/api";
import { AdapterInstall } from "../src/components/panels/AdapterInstall";
import { TooltipProvider } from "../src/components/ui/tooltip";
import "../src/styles.css";

type AdapterRequest = { path: string; body: unknown };

declare global {
  interface Window {
    getRemoteAdapterProofState: () => { requests: AdapterRequest[] };
  }
}

const requests: AdapterRequest[] = [];
let adapterPolls = 0;
const engine = new EngineApi();

// Route the real remote settings client to a deterministic stand-in for the other device.
engine.request = async (path, init = {}) => {
  const body = typeof init.body === "string" ? JSON.parse(init.body) as Record<string, unknown> : {};
  const respond = (value: unknown) => Response.json(value);

  if (path.endsWith("/agent-settings/adapter_install")) {
    requests.push({ path, body });
    return respond({ state: "installing", message: "" });
  }
  if (path.endsWith("/agent-settings/adapter_install_state")) {
    requests.push({ path, body });
    adapterPolls += 1;
    if (adapterPolls < 2) return respond({ state: "installing", message: "" });
    return respond({ state: "done", message: "" });
  }
  throw new Error(`Unexpected request to remote device: ${path}`);
};

const remoteApi = engine.remoteDeviceSettings("agent@other-device");
function RemoteProviderSettingsProof() {
  const [installable, setInstallable] = useState(true);
  const [connected, setConnected] = useState(false);
  return (
    <TooltipProvider>
      <section aria-label="Remote Provider settings" className="mx-auto flex w-full max-w-3xl flex-col gap-5 p-6">
        <header>
          <h1 className="text-lg font-semibold">Provider settings</h1>
          <p className="text-muted-foreground text-sm">Other computer · agent@other-device</p>
        </header>
        <section aria-label="Codex CLI Provider Details" className="bg-muted/50 flex flex-col gap-4 rounded-xl p-5">
          <h2 className="text-sm font-semibold">Codex CLI</h2>
          {installable ? <AdapterInstall api={remoteApi} adapter="codex-cli" onInstalled={() => {
            setInstallable(false);
            setConnected(true);
          }} /> : null}
          {connected ? <p role="status" className="text-sm">Connected.</p> : null}
        </section>
      </section>
    </TooltipProvider>
  );
}

const root = createRoot(document.getElementById("root")!);
root.render(<RemoteProviderSettingsProof />);

window.getRemoteAdapterProofState = () => ({ requests: [...requests] });
