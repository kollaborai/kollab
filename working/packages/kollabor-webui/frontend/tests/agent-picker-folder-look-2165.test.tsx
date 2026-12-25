import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { GemAppearance } from "@/api";
import { AgentPicker } from "@/components/agents/AgentPicker";
import type { LaunchChoice } from "@/components/agents/launch-choices";
import { GemAppearancePreview } from "@/components/gems/gem-appearance";

const home = "/home/marco";
const folderA = "/work/alpha";
const folderB = "/work/beta";
const appearance: GemAppearance = {
  home,
  gems: {
    koordinator: { avatar: { kind: "emoji", value: "🏠" } },
    [`koordinator@${folderA}`]: { avatar: { kind: "emoji", value: "🅰️" } },
    [`koordinator@${folderB}`]: { avatar: { kind: "emoji", value: "🅱️" } },
  },
};
const choice = {
  name: "koordinator",
  ref: "koordinator",
  role: "",
  rosterLabel: "",
  bundle: "",
  available: true,
  active: false,
  pool: true,
} as LaunchChoice;

function menu(folder: string) {
  return renderToStaticMarkup(
    <GemAppearancePreview appearance={appearance}>
      <AgentPicker id="new-session-gem" choices={[choice]} value="koordinator" onChange={() => {}} folder={folder} />
    </GemAppearancePreview>,
  );
}

describe("New Session agent look by folder #2165", () => {
  it("shows the selected folder's look after switching folders", () => {
    expect(menu(folderA)).toContain("🅰️");
    expect(menu(folderB)).toContain("🅱️");
    expect(menu(folderA)).not.toContain("🏠");
  });
});
