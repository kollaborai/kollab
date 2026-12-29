import { createRoot } from "react-dom/client";
import { GemAvatar } from "@/components/gems/GemAvatar";
import type { Activity, FurStyle, HairStyle, HatStyle } from "@/components/gems/gem-face";
import type { GemCrownPart } from "@/components/gems/gem-parts";
import type { GemCut } from "@/components/gems/gem-specs";
import hamburger from "../../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";

// #2632: the Hamburger Hat example on bare, hairy, furry and pointed gems, idle and at work, beside
// built-in hats on the same gems (those must look as they did before installed hats existed).
type Tile = { id: string; label: string; hair?: HairStyle; fur?: FurStyle; cut?: GemCut; activity: Activity; hat?: HatStyle; installed: boolean };
const BODIES: { id: string; label: string; hair?: HairStyle; fur?: FurStyle; cut?: GemCut }[] = [
  { id: "bare", label: "Bare" },
  { id: "hairy", label: "Hair", hair: "long" },
  { id: "furry", label: "Fur", fur: "shaggy" },
  { id: "pointed", label: "Pointed", cut: "trillion" },
];
const tiles: Tile[] = [];
for (const body of BODIES) {
  tiles.push({ ...body, id: `${body.id}-idle`, label: `${body.label}, idle`, activity: "idle", installed: true });
  tiles.push({ ...body, id: `${body.id}-typing`, label: `${body.label}, working`, activity: "typing", installed: true });
  tiles.push({ ...body, id: `${body.id}-top`, label: `${body.label}, Top Hat`, activity: "idle", hat: "top", installed: false });
  tiles.push({ ...body, id: `${body.id}-crown`, label: `${body.label}, Crown`, activity: "idle", hat: "crown", installed: false });
  tiles.push({ ...body, id: `${body.id}-none`, label: `${body.label}, no hat`, activity: "idle", hat: "none", installed: false });
}

function Grid() {
  return (
    <>
      {tiles.map((tile) => (
        <figure key={tile.id} data-tile={tile.id} data-installed={tile.installed ? "true" : "false"}>
          <GemAvatar
            gem="lapis"
            caste="communication"
            color={[30, 90, 180]}
            size={120}
            live
            activity={tile.activity}
            face="pill"
            season="none"
            hat={tile.installed ? undefined : tile.hat}
            hatPart={tile.installed ? (hamburger as GemCrownPart) : undefined}
            hair={tile.hair ?? "none"}
            fur={tile.fur ?? "none"}
            cut={tile.cut}
          />
          <figcaption>{tile.label}</figcaption>
        </figure>
      ))}
    </>
  );
}

createRoot(document.querySelector("#grid")!).render(<Grid />);
window.setTimeout(() => {
  document.querySelector("[data-status]")!.textContent = "Hamburger Hat on bare, hairy, furry and pointed gems; built-in hats beside it.";
  document.documentElement.dataset.gemCrownFixture = "ready";
}, 2500);
