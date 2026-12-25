import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chatToRestore } from "../src/restore-chat";

const web = { session_id: "web" };
const terminal = { session_id: "terminal", external: true };
const otherComputer = { session_id: "other-computer", external: true, device: "laptop" };

describe("the chat a phone opens first (#3369)", () => {
  it("is the computer's own agent, also when it was started in the terminal", () => {
    expect(chatToRestore([terminal, otherComputer], false, true)).toBe(terminal);
    expect(chatToRestore([web, terminal], false, true)).toBe(terminal);
    expect(chatToRestore([terminal], true, true)).toBeUndefined();
    expect(chatToRestore([], false, true)).toBeUndefined();
  });

  it("stays a click away in the web UI", () => {
    expect(chatToRestore([terminal], false, false)).toBeUndefined();
  });

  it("is asked for as a phone by the page", () => {
    const page = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
    expect(page).toContain("chatToRestore(result, openedRef.current, inPhoneApp(window.location.pathname))");
  });
});
