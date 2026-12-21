import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chatToRestore } from "../src/restore-chat";
import { startingChoice } from "../src/components/shell/starting-choice";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

function section(source: string, start: string, end: string): string {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from + start.length);
  if (from < 0 || to < 0) throw new Error(`App.tsx section not found: ${start}`);
  return source.slice(from, to);
}

describe("new session defaults (#2170)", () => {
  it("uses the computer loadout for a new chat and leaves approval mode to the computer", () => {
    const startChoiceFor = section(app, "const startChoiceFor =", "/** New Session's picks");
    const createSession = section(app, "const createSession = async", "/** Start an agent");
    const loadout = {
      name: "phone-default",
      profile: "openai-oauth",
      provider: "openai_responses",
      model: "gpt-6-luna",
      effort: "high",
    };
    const start = startingChoice([{ name: "openai-oauth", provider: "openai_responses" }], undefined, loadout);

    expect(start).toEqual({
      profile: "openai-oauth",
      provider: "openai_responses",
      model: "gpt-6-luna",
      effort: "high",
    });
    expect(startChoiceFor).toContain("result.default_loadout");
    expect(createSession).toContain("const start: ModelChoice = await startChoiceFor(folder, Boolean(pick.restore))");
    expect(createSession).toContain("profile: start.profile || \"default\"");
    expect(createSession).not.toMatch(/approval_mode\s*:/);
    expect(createSession).toContain("await applyModelChoice(api, session, pick, keptByHand)");
  });

  it("restores a session with its own approval mode", () => {
    const loadSessions = section(app, "const loadSessions = useCallback", "const loadProfiles =");
    const restore = section(app, "const first = chatToRestore", "// What's New never competes");
    const resumed = { session_id: "existing", approval_mode: "confirm_all" };

    expect(chatToRestore([resumed], false)).toBe(resumed);
    expect(loadSessions).toContain("setSessions((current) => reuseIfEqual(current, next))");
    expect(restore).toContain("setActiveId(first.session_id)");
  });
});
