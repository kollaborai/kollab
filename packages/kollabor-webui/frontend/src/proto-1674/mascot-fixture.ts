// Prototype data for the #1674 mascot picker mockup. Shown only with ?mascotProto=1; the real
// catalog comes from GET /agents/mascots once #1674 lands.
// Clay Walker stills are rendered from its body.glb (Stroll at 0.6 s), with and without its cap part.
import clayPose from "./clay-walker-pose.png";
import clayCap from "./clay-walker-cap.png";
import puddlePoster from "./puddle.png";
import hamburgerHat from "./hamburger-hat.svg";
import hamburgerManifest from "./local.hamburger-hat.json";
import clayManifest from "./local.clay-walker.json";
import puddleManifest from "./local.puddle.json";

export type ProtoPart = { id: string; label: string; profile: string; art?: string };
export type ProtoMascot = {
  id: string;
  label: string;
  poster: string;
  headwear: string;
  /** Thumbnail zoom toward the head, so a full-body figure reads at tile size. */
  zoom: number;
  /** The still to show while a part is worn. */
  wearing?: Record<string, string>;
};

export const PROTO_MASCOTS: readonly ProtoMascot[] = [
  {
    id: clayManifest.id,
    label: clayManifest.label,
    poster: clayPose,
    headwear: clayManifest.slots.headwear.profile,
    zoom: 1.9,
    wearing: { "local.clay-walker-headwear": clayCap },
  },
  { id: puddleManifest.id, label: puddleManifest.label, poster: puddlePoster, headwear: puddleManifest.slots.headwear.profile, zoom: 1.15 },
];

/** Installed wearables. The gem crown is the built-in gem's headwear profile. */
export const PROTO_PARTS: readonly ProtoPart[] = [
  { id: hamburgerManifest.id, label: hamburgerManifest.label, profile: hamburgerManifest.profile, art: hamburgerHat },
  { id: "local.clay-walker-headwear", label: "Flat Cap", profile: clayManifest.slots.headwear.profile },
];

export const GEM_CROWN = "gem.crown.v1";
export const PROTO_MISSING = "Space Cadet";

/** Who a hat profile fits, for the line under the Hat tab's installed hats. */
export const fitsLabel = (profile: string) => PROTO_MASCOTS.find((item) => item.headwear === profile)?.label ?? "gems";

const param = (name: string) => new URLSearchParams(window.location.search).get(name) === "1";
export const mascotProtoEnabled = () => param("mascotProto");
export const mascotMissingPickEnabled = () => param("missingPick");
