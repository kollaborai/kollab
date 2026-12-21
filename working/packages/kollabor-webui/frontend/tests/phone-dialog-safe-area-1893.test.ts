import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");

test.each([
  ["Agent Library", "src/components/agents/AgentLibrary.tsx", "92vh"],
  ["Gem Studio", "src/components/gems/GemStudio.tsx", "92vh"],
  ["Profiles", "src/components/shell/ProfilesDialog.tsx", "85vh"],
  ["Setup Guide", "src/setup/SetupGuide.tsx", "80dvh"],
])("%s keeps its preferred dialog height within the safe area", (_name, file, preferredHeight) => {
  expect(read(file)).toContain(`max-h-[min(${preferredHeight},calc(100dvh-2*var(--safe-top)))]`);
});
