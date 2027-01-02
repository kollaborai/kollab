import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

it("announces a session delete error while the active chat remains open", () => {
  expect(app).toMatch(/activeSession\s*&&\s*error\s*\?\s*\([\s\S]*?<NoticeBar[\s\S]*?urgent[\s\S]*?\{error\}/);
});

it("says the session was not deleted before the server's reason", () => {
  expect(app).toMatch(/`This session was not deleted\. \$\{errorText\(reason\)\}`/);
});

it("clears a failed delete notice when another chat opens or a delete starts", () => {
  expect(app).toMatch(/const deleteSession = async \(sessionId: string\) => \{\s*if \(!\(await requestDraftLeave\(\)\)\) return;\s*openedRef\.current = true;\s*const operation = \+\+operationRef\.current;\s*setError\(null\);/);
  expect(app).toMatch(/setActiveId\(sessionId\);\s*setError\(null\);/);
});
