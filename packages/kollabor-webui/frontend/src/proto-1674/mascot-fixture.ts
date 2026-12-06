import clayPoster from "./clay-walker.png";
import puddlePoster from "./puddle.png";
import hamburgerManifest from "./local.hamburger-hat.json";
import clayManifest from "./local.clay-walker.json";
import puddleManifest from "./local.puddle.json";

export const mascotFixture = {
  installedCount: 3,
  characters: [
    { id: clayManifest.id, label: clayManifest.label, poster: clayPoster, slot: "Headwear", source: "Installed" },
    { id: puddleManifest.id, label: puddleManifest.label, poster: puddlePoster, slot: "Headwear", source: "Installed" },
  ],
  part: {
    id: hamburgerManifest.id,
    label: hamburgerManifest.label,
    slot: "Headwear",
    source: "Installed",
  },
  missingPick: { id: "local.birthday-crown", label: "Birthday Crown", installed: false },
} as const;

export type MascotChoice = "gem" | "clay-walker" | "puddle" | "picture" | "emoji" | "initials" | "roster";

export function mascotProtoEnabled() {
  return new URLSearchParams(window.location.search).get("mascotProto") === "1";
}

export function mascotMissingPickEnabled() {
  return new URLSearchParams(window.location.search).get("missingPick") === "1";
}
