import {
  mountMascotHost,
  type MascotAssetLoader,
  type MascotCharacterItem,
  type MascotPartItem,
  type MascotRenderInput,
} from "../../src/components/mascots/index.ts";
import clayManifestJson from "../../../../../bundles/mascots/examples/clay-walker/local.clay-walker.json";
import headwearJson from "../../../../../bundles/mascots/examples/clay-walker/local.clay-walker-headwear.json";
import puddleManifestJson from "../../../../../bundles/mascots/examples/puddle/local.puddle.json";
import bodyUrl from "../../../../../bundles/mascots/examples/clay-walker/body.glb?url";
import headwearUrl from "../../../../../bundles/mascots/examples/clay-walker/headwear.glb?url";
import posterUrl from "../../../../../bundles/mascots/examples/clay-walker/poster.png?url";
import puddlePosterUrl from "../../../../../bundles/mascots/examples/puddle/poster.png?url";

const character = { ...clayManifestJson, source: "local", revision: "fixture-clay-1" } as MascotCharacterItem;
const puddleCharacter = { ...puddleManifestJson, source: "local", revision: "fixture-puddle-1" } as MascotCharacterItem;
const headwear = { ...headwearJson, source: "local", revision: "fixture-hat-1" } as MascotPartItem;
const loader: MascotAssetLoader = async (manifest, role) => {
  const url = role === "poster" ? posterUrl : manifest.id === headwear.id ? headwearUrl : bodyUrl;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`fixture asset failed: ${response.status}`);
  return role === "poster" ? response.blob() : response.arrayBuffer();
};

function input(activity: MascotRenderInput["activity"]): MascotRenderInput {
  return {
    appearance: { character, parts: { headwear } },
    activity,
    viewport: { width: 240, height: 240, devicePixelRatio: Math.min(window.devicePixelRatio, 2) },
    presentation: { live: true, reducedMotion: false },
  };
}

const puddleLoader: MascotAssetLoader = async (_manifest, role) => {
  const response = await fetch(puddlePosterUrl);
  if (!response.ok) throw new Error(`Puddle poster failed: ${response.status}`);
  return role === "poster" ? response.blob() : new ArrayBuffer(0);
};

const puddleInput: MascotRenderInput = {
  appearance: { character: puddleCharacter },
  activity: "idle",
  viewport: { width: 200, height: 200, devicePixelRatio: Math.min(window.devicePixelRatio, 2) },
  presentation: { live: true, reducedMotion: false },
};
const stillInput: MascotRenderInput = {
  ...input("idle"),
  presentation: { live: true, reducedMotion: true },
};

const strollCanvas = document.querySelector<HTMLCanvasElement>("#stroll")!;
const startledCanvas = document.querySelector<HTMLCanvasElement>("#startled")!;
const stroll = mountMascotHost(strollCanvas, input("idle"), loader);
const startled = mountMascotHost(startledCanvas, input("error"), loader);
const puddle = mountMascotHost(document.querySelector<HTMLCanvasElement>("#puddle")!, puddleInput, puddleLoader);
const still = mountMascotHost(document.querySelector<HTMLCanvasElement>("#still")!, stillInput, loader);
// The editor adds a hat to a character that is already on screen.
const bareStill: MascotRenderInput = { ...stillInput, appearance: { character: stillInput.appearance.character } };
const hatLater = mountMascotHost(document.querySelector<HTMLCanvasElement>("#hat-later")!, bareStill, loader);
window.setTimeout(() => hatLater.update(stillInput), 900);
const injected = mountMascotHost(
  document.querySelector<HTMLCanvasElement>("#injected")!,
  input("idle"),
  loader,
  {
    render(_scene, _camera, output, _canvas, width, height) {
      output.fillStyle = "#8b4c25";
      output.fillRect(width * 0.2, height * 0.2, width * 0.6, height * 0.6);
      document.documentElement.dataset.mascotInjectedBackend = "rendered";
    },
  },
);
const status = document.querySelector<HTMLElement>("[data-status]")!;

window.setTimeout(() => {
  status.textContent = "Host fixture ready; checking animated clips, 2D frames and the still fallback.";
  document.documentElement.dataset.mascotFixture = "ready";
}, 1800);

window.addEventListener("pagehide", () => {
  stroll.dispose();
  startled.dispose();
  puddle.dispose();
  still.dispose();
  hatLater.dispose();
  injected.dispose();
});
