import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
const thread = readFileSync(new URL("../src/components/assistant-ui/thread.tsx", import.meta.url), "utf8");

it("shows queue-panel Send Now for harness sessions", () => {
  expect(app).toContain("queuePanel={<WebQueuePanelMount />}");
});

it("keeps Cmd/Ctrl+Enter Send Now enabled for harness sessions", () => {
  expect(thread).toContain("const sendsNowAvailable = typeof store.sendNow === \"function\";");
  expect(thread).toContain("submitSendsNow.current && sendsNowAvailable");
  expect(thread).toContain("event.metaKey || event.ctrlKey");
});
