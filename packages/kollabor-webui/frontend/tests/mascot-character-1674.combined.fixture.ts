import { AnimationMixer, Vector3 } from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { gemEngine, gemEngineMascotBackend, type GemProps } from "../src/components/gems/gem-engine";
import hamburgerJson from "../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";
import clayJson from "../../../../bundles/mascots/examples/clay-walker/local.clay-walker.json";
import headwearJson from "../../../../bundles/mascots/examples/clay-walker/local.clay-walker-headwear.json";
import catalogResponse from "./fixtures/issue-1674-engine-catalog-response.json";
import clayBodyUrl from "../../../../bundles/mascots/examples/clay-walker/body.glb?url";
import clayHeadwearUrl from "../../../../bundles/mascots/examples/clay-walker/headwear.glb?url";
import clayPosterUrl from "../../../../bundles/mascots/examples/clay-walker/poster.png?url";
import { mountMascotHost } from "../src/components/mascots/host";
import type { Mascot3DBackend } from "../src/components/mascots/three-host";
import { validateGemOverlayPart, type GemOverlayPart } from "../src/components/gems/gem-parts";
import type { MascotAssetLoader, MascotCharacterItem, MascotPartItem, MascotRenderInput } from "../src/components/mascots/types";

const hamburger = hamburgerJson satisfies GemOverlayPart;
const catalogCharacter = catalogResponse.items.find((item) => item.id === "local.clay-walker");
const catalogHeadwear = catalogResponse.items.find((item) => item.id === "local.clay-walker-headwear");
const catalogHamburger = catalogResponse.items.find((item) => item.id === "local.hamburger-hat");
if (!catalogCharacter || !catalogHeadwear || !catalogHamburger) throw new Error("Refreshed engine catalog is missing an example item");

const character = { ...clayJson, source: catalogCharacter.source, revision: catalogCharacter.revision } satisfies MascotCharacterItem;
const headwear = { ...headwearJson, source: catalogHeadwear.source, revision: catalogHeadwear.revision } satisfies MascotPartItem;
if (catalogHamburger.revision !== "c6c0e1e3c7aacd519d3f4cd196a86b34e66ba76b874bf203988baf8a51287e9d") {
  throw new Error("Captured engine catalog does not contain the refined Hamburger Hat revision");
}
if (!validateGemOverlayPart(hamburger)) throw new Error("The actual Hamburger Hat example no longer matches the Gem overlay contract");

const loadCounts = { model: 0, poster: 0, headwear: 0 };
const loadClayAsset: MascotAssetLoader = async (manifest, role) => {
  const url = role === "poster" ? clayPosterUrl : manifest.id === headwear.id ? clayHeadwearUrl : clayBodyUrl;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Clay fixture asset failed: ${response.status}`);
  if (role === "poster") loadCounts.poster += 1;
  else if (manifest.id === headwear.id) loadCounts.headwear += 1;
  else loadCounts.model += 1;
  return role === "poster" ? response.blob() : response.arrayBuffer();
};

function renderInput(presentation: { live: boolean; reducedMotion: boolean } = { live: true, reducedMotion: false }): MascotRenderInput {
  return {
    appearance: { character, parts: { headwear } },
    activity: "idle",
    viewport: { width: 240, height: 240, devicePixelRatio: Math.min(window.devicePixelRatio || 1, 2) },
    presentation,
  };
}

function canvas(label: string, width: number, height = width): HTMLCanvasElement {
  const figure = document.createElement("figure");
  const element = document.createElement("canvas");
  element.width = width;
  element.height = height;
  element.setAttribute("aria-label", label);
  const caption = document.createElement("figcaption");
  caption.textContent = label;
  figure.append(element, caption);
  return element;
}

function alphaPixels(element: HTMLCanvasElement): number {
  const ctx = element.getContext("2d");
  if (!ctx) return 0;
  const data = ctx.getImageData(0, 0, element.width, element.height).data;
  let count = 0;
  for (let index = 3; index < data.length; index += 4) if (data[index]! > 0) count += 1;
  return count;
}

function pixels(element: HTMLCanvasElement): Uint8ClampedArray {
  const ctx = element.getContext("2d");
  if (!ctx) throw new Error("Canvas 2D context was unavailable");
  return ctx.getImageData(0, 0, element.width, element.height).data;
}

function pixelDelta(a: Uint8ClampedArray, b: Uint8ClampedArray): number {
  if (a.length !== b.length) return Number.POSITIVE_INFINITY;
  let delta = 0;
  for (let i = 0; i < a.length; i += 1) delta += Math.abs(a[i]! - b[i]!);
  return delta;
}

function scaledPixelDelta(canvasA: HTMLCanvasElement, canvasB: HTMLCanvasElement): number {
  const normalized = document.createElement("canvas");
  normalized.width = canvasA.width;
  normalized.height = canvasA.height;
  const ctx = normalized.getContext("2d");
  if (!ctx) return Number.POSITIVE_INFINITY;
  ctx.drawImage(canvasB, 0, 0, normalized.width, normalized.height);
  return pixelDelta(pixels(canvasA), pixels(normalized));
}

async function waitUntil(predicate: () => boolean, label: string, maxMs = 10_000): Promise<void> {
  const started = performance.now();
  while (!predicate()) {
    if (performance.now() - started > maxMs) throw new Error(`Timed out waiting for ${label}`);
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  }
}

async function parseGLB(bytes: ArrayBuffer) {
  return new Promise<Awaited<ReturnType<GLTFLoader["parse"]>>>((resolve, reject) => {
    new GLTFLoader().parse(bytes, "", resolve, reject);
  });
}

async function measureAttachmentMotion(): Promise<number> {
  const [bodyResponse, hatResponse] = await Promise.all([fetch(clayBodyUrl), fetch(clayHeadwearUrl)]);
  if (!bodyResponse.ok || !hatResponse.ok) throw new Error("Clay attachment source assets did not load");
  const [body, hat] = await Promise.all([parseGLB(await bodyResponse.arrayBuffer()), parseGLB(await hatResponse.arrayBuffer())]);
  const anchor = body.scene.getObjectByName("Headwear");
  if (!anchor || !body.animations.length) throw new Error("Clay model has no animated Headwear anchor");
  anchor.add(hat.scene);
  const mixer = new AnimationMixer(body.scene);
  mixer.clipAction(body.animations[0]!).play();
  mixer.setTime(0);
  body.scene.updateMatrixWorld(true);
  const start = hat.scene.getWorldPosition(new Vector3()).clone();
  mixer.setTime(0.5);
  body.scene.updateMatrixWorld(true);
  const end = hat.scene.getWorldPosition(new Vector3()).clone();
  mixer.stopAllAction();
  return start.distanceTo(end);
}

export type CombinedMascotFixtureHandle = { dispose(): void };

/** Browser proof: Gem owns the sole WebGL backend; Clay receives it by injection. */
export async function runCombinedGemClayFixture(backend: Mascot3DBackend): Promise<Record<string, unknown>> {
  if (backend !== gemEngineMascotBackend) throw new Error("Fixture must receive GemEngine's released shared backend");
  const root = document.querySelector<HTMLElement>("#fixture");
  if (!root) throw new Error("Combined fixture root is missing");
  const primary = document.createElement("section");
  primary.className = "primary";
  primary.innerHTML = "<h1>Issue 1674 shared Gem + Clay renderer</h1>";
  const rowLoad = document.createElement("section");
  rowLoad.className = "row-load";
  rowLoad.innerHTML = "<h2>24 Gem row load</h2>";
  const claySection = document.createElement("section");
  claySection.className = "clay-hosts";
  claySection.innerHTML = "<h2>Two live Clay hosts</h2>";
  const fallbackSection = document.createElement("section");
  fallbackSection.className = "fallbacks";
  fallbackSection.innerHTML = "<h2>Static and reduced-motion fallbacks</h2>";
  root.replaceChildren(primary, claySection, fallbackSection, rowLoad);

  let successfulWebGLContexts = 0;
  const webglCanvases: HTMLCanvasElement[] = [];
  const webglContextSet = new Set<WebGLRenderingContext | WebGL2RenderingContext>();
  let activeWebGLContext: WebGLRenderingContext | WebGL2RenderingContext | null = null;
  const prototype = HTMLCanvasElement.prototype as unknown as { getContext: (...args: unknown[]) => unknown };
  const originalGetContext = prototype.getContext;
  prototype.getContext = function (type: unknown, ...args: unknown[]) {
    const context = originalGetContext.call(this, type, ...args);
    if (typeof type === "string" && /^webgl(?:2)?$/.test(type) && context) {
      const gl = context as WebGLRenderingContext | WebGL2RenderingContext;
      if (!webglContextSet.has(gl)) {
        webglContextSet.add(gl);
        webglCanvases.push(this as HTMLCanvasElement);
      }
      successfulWebGLContexts = webglContextSet.size;
      activeWebGLContext = gl;
    }
    return context;
  };

  const gemCanvases: HTMLCanvasElement[] = [];
  const gemMounts: HTMLCanvasElement[] = [];
  let rowMountMs = 0;
  const mountStarted = performance.now();
  for (let index = 0; index < 24; index += 1) {
    const size = index < 2 ? 128 : 36;
    const element = canvas(`Gem row ${index + 1}`, size);
    (index < 2 ? primary : rowLoad).append(element.parentElement!);
    const props: GemProps = {
      gem: index % 2 === 0 ? "lapis" : "azure",
      caste: "gem",
      size,
      live: true,
      season: "none",
      lookKey: `issue-1674-row-${index}`,
      ...(index === 0 ? { mascotParts: { headwear: hamburger } } : {}),
    };
    if (!gemEngine.mount(element, props)) throw new Error(`GemEngine rejected row ${index + 1}`);
    gemCanvases.push(element);
    gemMounts.push(element);
  }
  rowMountMs = performance.now() - mountStarted;

  const clayCanvases = [canvas("Clay Walker live host 1", 240), canvas("Clay Walker live host 2", 240)];
  clayCanvases.forEach((element) => claySection.append(element.parentElement!));
  const clayHosts = clayCanvases.map((element) => mountMascotHost(element, renderInput(), loadClayAsset, backend));

  const staticCanvas = canvas("Clay poster while live presentation is disabled", 240);
  const reducedCanvas = canvas("Clay poster under reduced motion", 240);
  fallbackSection.append(staticCanvas.parentElement!, reducedCanvas.parentElement!);
  const staticHost = mountMascotHost(staticCanvas, renderInput({ live: false, reducedMotion: false }), loadClayAsset, backend);
  const reducedHost = mountMascotHost(reducedCanvas, renderInput({ live: true, reducedMotion: true }), loadClayAsset, backend);

  await waitUntil(
    () => gemCanvases.every((element) => alphaPixels(element) > 0)
      && clayCanvases.every((element) => alphaPixels(element) > 0)
      && alphaPixels(staticCanvas) > 0 && alphaPixels(reducedCanvas) > 0,
    "24 Gem rows, two live Clay hosts and static posters to paint",
  );
  const firstPaintMs = performance.now() - mountStarted;
  const gemRowsPaintedAtFirstFrame = gemCanvases.filter((element) => alphaPixels(element) > 0).length;
  const initialClayPixels = clayCanvases.map(pixels);
  await waitUntil(() => loadCounts.model >= 2 && loadCounts.headwear >= 2, "two Clay body and headwear assets to load");
  await waitUntil(
    () => clayCanvases.some((element, index) => pixelDelta(initialClayPixels[index]!, pixels(element)) > 0),
    "Clay animation to advance with attached headwear",
  );

  const attachmentMotion = await measureAttachmentMotion();
  if (attachmentMotion <= 0.001) throw new Error(`Clay headwear anchor did not move (${attachmentMotion})`);
  document.documentElement.dataset.combinedLiveReady = "true";

  const posterPixelCount = alphaPixels(staticCanvas);
  const modelLoadsBeforeFallbacks = loadCounts.model;
  const fallbackPainted = alphaPixels(staticCanvas) > 0 && alphaPixels(reducedCanvas) > 0;
  const fallbacksAvoidModelLoads = loadCounts.model === modelLoadsBeforeFallbacks;

  // Reuse the backend's empty-scene pass to prove it clears its target before a new draw.
  const clearProbeCanvas = document.createElement("canvas");
  clearProbeCanvas.width = 240;
  clearProbeCanvas.height = 240;
  const clayCtx = clearProbeCanvas.getContext("2d");
  if (!clayCtx) throw new Error("Shared backend clear probe has no 2D context");
  const { Scene, PerspectiveCamera } = await import("three");
  const emptyScene = new Scene();
  const emptyCamera = new PerspectiveCamera(35, 1, 0.01, 100);
  emptyCamera.position.z = 3;
  backend.render(emptyScene, emptyCamera, clayCtx, clearProbeCanvas, 240, 240);
  const stalePixelsAfterEmptyPass = alphaPixels(clearProbeCanvas);

  // Exercise Clay's restoration subscription with a deliberate backend notification on a healthy context.
  const loadsBeforeNotification = loadCounts.model;
  window.dispatchEvent(new Event("mascot-webgl-context-restored"));
  await waitUntil(() => loadCounts.model >= loadsBeforeNotification + 2, "notification to reload both Clay models");

  // Visibility suspension is checked independently from dispose; restore the native descriptor afterwards.
  const ownHiddenDescriptor = Object.getOwnPropertyDescriptor(document, "hidden");
  Object.defineProperty(document, "hidden", { configurable: true, value: true });
  document.dispatchEvent(new Event("visibilitychange"));
  const suspendedPixels = clayCanvases.map(pixels);
  await new Promise<void>((resolve) => setTimeout(resolve, 350));
  const suspendStable = clayCanvases.every((element, index) => pixelDelta(suspendedPixels[index]!, pixels(element)) === 0);
  if (ownHiddenDescriptor) Object.defineProperty(document, "hidden", ownHiddenDescriptor);
  else delete (document as Document & { hidden?: boolean }).hidden;
  document.dispatchEvent(new Event("visibilitychange"));

  const activeGLCanvas = webglCanvases[0];
  const activeGL = activeWebGLContext;
  if (!activeGLCanvas || !activeGL) throw new Error("GemEngine did not create its single observed WebGL context");
  const clayPixelsBeforeLoss = clayCanvases.map(pixels);
  let backendLossNotifications = 0;
  const countBackendLoss = () => { backendLossNotifications += 1; };
  window.addEventListener("mascot-webgl-context-lost", countBackendLoss);
  const lossExtension = activeGL.getExtension("WEBGL_lose_context");
  if (!lossExtension) throw new Error("Browser has no WEBGL_lose_context extension");
  const contextLost = new Promise<void>((resolve, reject) => {
    activeGLCanvas.addEventListener("webglcontextlost", () => resolve(), { once: true });
    setTimeout(() => reject(new Error("Browser did not deliver webglcontextlost")), 3000);
  });
  lossExtension.loseContext();
  await contextLost;
  await waitUntil(
    () => clayCanvases.every((element, index) => pixelDelta(clayPixelsBeforeLoss[index]!, pixels(element)) > 0),
    "Clay hosts to replace their last live frame after WebGL loss",
  );
  const lossPosterDeltas = clayCanvases.map((element) => scaledPixelDelta(element, staticCanvas));
  const lossFrameChanges = clayCanvases.every((element, index) => pixelDelta(clayPixelsBeforeLoss[index]!, pixels(element)) > 0);
  const lossPosterFallback = lossFrameChanges && clayCanvases.every((element) => alphaPixels(element) > 0);
  window.removeEventListener("mascot-webgl-context-lost", countBackendLoss);

  let physicalRestoreObserved = false;
  const restored = new Promise<boolean>((resolve) => {
    activeGLCanvas.addEventListener("webglcontextrestored", () => resolve(true), { once: true });
    setTimeout(() => resolve(false), 1800);
  });
  lossExtension.restoreContext();
  physicalRestoreObserved = await restored;
  if (physicalRestoreObserved) {
    await waitUntil(() => loadCounts.model >= loadsBeforeNotification + 4, "Clay models to reload after physical restoration");
    await waitUntil(() => clayCanvases.every((element) => alphaPixels(element) > 0), "Clay hosts to paint after physical restoration");
  }

  const result: Record<string, unknown> = {
    status: "passed",
    backendInjected: backend === gemEngineMascotBackend,
    webglContexts: successfulWebGLContexts,
    webglCanvasCount: webglCanvases.length,
    devicePixelRatio: window.devicePixelRatio || 1,
    gemRows: gemCanvases.length,
    gemRowsPaintedAtFirstFrame,
    gemRowsPaintedAfterPhysicalRestore: physicalRestoreObserved
      ? gemCanvases.filter((element) => alphaPixels(element) > 0).length
      : null,
    twoLiveClayHosts: clayCanvases.length,
    clayModelLoads: loadCounts.model,
    clayHeadwearLoads: loadCounts.headwear,
    clayPosterLoads: loadCounts.poster,
    rowMountMs: Number(rowMountMs.toFixed(2)),
    firstPaintMs: Number(firstPaintMs.toFixed(2)),
    attachmentMotionWorldUnits: Number(attachmentMotion.toFixed(5)),
    stalePixelsAfterEmptyPass,
    fallbackPainted,
    posterPixels: posterPixelCount,
    fallbacksAvoidModelLoads,
    notificationDrivenReload: loadCounts.model >= loadsBeforeNotification + 2,
    notificationSource: "synthetic mascot-webgl-context-restored event while context healthy",
    suspendStable,
    lossPosterFallback,
    lossFrameChanges,
    backendLossNotifications,
    lossPosterPixelDeltas: lossPosterDeltas,
    clayCanvasSizesAfterLoss: clayCanvases.map((element) => [element.width, element.height]),
    physicalRestoreObserved,
    catalogRevision: catalogResponse.catalogRevision,
    hamburgerRevision: catalogHamburger.revision,
    assetSource: "actual released Clay and Hamburger Hat example files; captured engine catalog response",
  };
  (window as Window & { __combinedMascotResult?: Record<string, unknown> }).__combinedMascotResult = result;
  if (successfulWebGLContexts !== 1 || webglCanvases.length !== 1 || gemCanvases.length !== 24
    || gemRowsPaintedAtFirstFrame !== 24 || clayCanvases.length !== 2 || stalePixelsAfterEmptyPass !== 0
    || !fallbackPainted || !fallbacksAvoidModelLoads || !result.notificationDrivenReload || !suspendStable || !lossPosterFallback) {
    throw new Error(`Combined shared-renderer assertions failed: ${JSON.stringify(result)}`);
  }

  // Dispose and prove both host output surfaces clear; the single shared Gem renderer remains owned by GemEngine.
  clayHosts.forEach((host) => host.dispose());
  staticHost.dispose();
  reducedHost.dispose();
  gemMounts.forEach((element) => gemEngine.unmount(element));
  prototype.getContext = originalGetContext;
  result.disposedCanvasPixels = [...clayCanvases, staticCanvas, reducedCanvas].map(alphaPixels);
  result.disposed = result.disposedCanvasPixels.every((count) => count === 0);
  if (!result.disposed) throw new Error(`Clay dispose did not clear output: ${JSON.stringify(result)}`);
  (window as Window & { __combinedMascotResult?: Record<string, unknown> }).__combinedMascotResult = result;
  return result;
}

declare global {
  interface Window { __combinedMascotPromise?: Promise<Record<string, unknown>> }
}

window.__combinedMascotPromise = runCombinedGemClayFixture(gemEngineMascotBackend).then((result) => {
  const report = document.createElement("pre");
  report.id = "fixture-result";
  report.textContent = JSON.stringify(result, null, 2);
  document.body.append(report);
  return result;
}).catch((error: unknown) => {
  const message = error instanceof Error ? error.stack ?? error.message : String(error);
  (window as Window & { __combinedMascotError?: string }).__combinedMascotError = message;
  const report = document.createElement("pre");
  report.id = "fixture-error";
  report.textContent = message;
  document.body.append(report);
  throw error;
});
