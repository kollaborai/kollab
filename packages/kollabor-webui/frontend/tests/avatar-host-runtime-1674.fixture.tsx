import React, { useEffect } from "react";
import { createRoot } from "react-dom/client";
import { EngineApi, type GemAppearance } from "../src/api.ts";
import { Avatar, AvatarImageProvider } from "../src/components/agents/Avatar.tsx";
import { useMascotCatalog } from "../src/components/agents/mascot-catalog.tsx";
import { GemAppearancePreview, GemAppearanceProvider } from "../src/components/gems/gem-appearance.tsx";
import { gemEngine, gemEngineMascotBackend } from "../src/components/gems/gem-engine.ts";

type FixtureConfig = { apiBaseUrl: string; token: string };
const config = (window as unknown as { __avatarHostFixtureConfig?: FixtureConfig }).__avatarHostFixtureConfig;
if (!config) throw new Error("Avatar host fixture config was not injected");
const api = new EngineApi();
api.setBaseUrl(config.apiBaseUrl);
api.setToken(config.token);
const fixtureAppearance: GemAppearance = {
  home: "",
  gems: { lapis: { partsByCharacter: { "kollab.gem": { headwear: "local.hamburger-hat" } } } },
};
const assetRequests = { model: 0, poster: 0 };
const originalGetMascotAsset = api.getMascotAsset.bind(api);
api.getMascotAsset = (id, revision, role) => {
  assetRequests[role] += 1;
  return originalGetMascotAsset(id, revision, role);
};
api.getGemAppearance = async () => fixtureAppearance;
let catalogHeadwearReachedGemEngine: string | null = null;
const originalGemMount = gemEngine.mount.bind(gemEngine);
const originalGemUpdate = gemEngine.update.bind(gemEngine);
const recordGemCatalogProps = (props: Parameters<typeof gemEngine.mount>[1]) => {
  if (props.gem === "lapis") catalogHeadwearReachedGemEngine = props.mascotParts?.headwear?.id ?? null;
};
gemEngine.mount = (canvas, props, capture) => {
  recordGemCatalogProps(props);
  return originalGemMount(canvas, props, capture);
};
gemEngine.update = (canvas, props) => {
  recordGemCatalogProps(props);
  return originalGemUpdate(canvas, props);
};

const failingApi = new EngineApi();
failingApi.setBaseUrl(config.apiBaseUrl);
failingApi.setToken(config.token);
failingApi.getGemAppearance = api.getGemAppearance;
failingApi.getMascotAsset = async () => { throw new Error("fixture forces poster and model failure"); };

const seenContexts = new WeakSet<object>();
let uniqueWebGLContexts = 0;
const originalGetContext = HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext = function (type: string, ...args: unknown[]) {
  const context = originalGetContext.call(this, type, ...args);
  if (/^(webgl2?|experimental-webgl)$/.test(type) && context && !seenContexts.has(context as object)) {
    seenContexts.add(context as object);
    uniqueWebGLContexts += 1;
  }
  return context;
} as typeof HTMLCanvasElement.prototype.getContext;

let gemBackendRenders = 0;
const originalRender = gemEngineMascotBackend.render;
gemEngineMascotBackend.render = (...args) => {
  gemBackendRenders += 1;
  return originalRender(...args);
};

function CatalogProof() {
  const { snapshot, error } = useMascotCatalog();
  useEffect(() => {
    const rows = snapshot?.items.map(({ id, manifest }) => ({ id, kind: manifest.kind })) ?? [];
    (window as unknown as { __avatarCatalogProof?: unknown }).__avatarCatalogProof = {
      catalogRevision: snapshot?.revision ?? null,
      rows,
      error: error ? String(error) : null,
    };
  }, [snapshot, error]);
  return <output id="catalog-proof">{snapshot ? `${snapshot.items.length} catalog entries` : "Loading actual engine catalog"}</output>;
}

function AvatarHostProof() {
  return (
    <GemAppearanceProvider api={api}>
      <GemAppearancePreview appearance={fixtureAppearance}>
        <AvatarImageProvider api={api}>
          <CatalogProof />
          <Avatar gem="lapis" size={72} label="Lapis" />
          <Avatar
            avatar={{ kind: "mascot", id: "local.clay-walker" }}
            displayName="Clay Walker"
            folder=""
            gem="avatar-host-fixture"
            size={180}
            label="Redesigned Clay Walker"
            live
            animationPriority="active"
            state="idle"
            activity="idle"
          />
          <Avatar
            avatar={{ kind: "mascot", id: "local.clay-walker" }}
            displayName="Clay List"
            folder=""
            gem="still-list-fixture"
            size={72}
            label="Still list mascot"
            live
            state="working"
          />
          <GemAppearanceProvider api={failingApi}>
            <GemAppearancePreview appearance={fixtureAppearance}>
              <AvatarImageProvider api={failingApi}>
                <Avatar
                  avatar={{ kind: "mascot", id: "local.clay-walker" }}
                  displayName="No Render"
                  gem="fallback-fixture"
                  size={72}
                  label="No Render"
                  live
                  animationPriority="active"
                />
              </AvatarImageProvider>
            </GemAppearancePreview>
          </GemAppearanceProvider>
        </AvatarImageProvider>
      </GemAppearancePreview>
    </GemAppearanceProvider>
  );
}

(window as unknown as { __avatarHostFixtureEvidence?: () => unknown }).__avatarHostFixtureEvidence = () => ({
  catalog: (window as unknown as { __avatarCatalogProof?: unknown }).__avatarCatalogProof ?? null,
  uniqueWebGLContexts,
  gemBackendRenders,
  catalogHeadwearReachedGemEngine,
  mascotAssetRequests: assetRequests,
  listRowsRemainStill: assetRequests.model === 1,
  canvasCount: document.querySelectorAll("canvas").length,
  initialsFallback: [...document.querySelectorAll('[role="img"][aria-label="No Render"]')].some((node) => node.textContent === "NR"),
});

createRoot(document.querySelector("#root")!).render(<AvatarHostProof />);
