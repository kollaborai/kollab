import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

it("hides queue-panel Send Now for harness sessions (#2254)", () => {
  expect(app).toContain("queuePanel={<WebQueuePanelMount canSendNow={!Boolean(session.harness)} />}");
});
