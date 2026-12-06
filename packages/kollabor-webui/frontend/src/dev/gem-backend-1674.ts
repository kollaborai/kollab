import {
  ACESFilmicToneMapping,
  BoxGeometry,
  Color,
  LinearSRGBColorSpace,
  Mesh,
  MeshBasicMaterial,
  PerspectiveCamera,
  Scene,
  Vector4,
  WebGLRenderTarget,
  type WebGLRenderer,
} from "three";
import { gemEngine, gemEngineMascotBackend } from "../components/gems/gem-engine.ts";

/** Standalone renderer fixture: a regular Gem and a custom scene on one GemEngine context. */
export async function runGemBackend1674Fixture(root: HTMLElement): Promise<Record<string, unknown>> {
  const status = document.createElement("p");
  status.id = "gem-backend-status";
  status.textContent = "Starting shared Gem renderer fixture";
  const row = document.createElement("div");
  row.style.cssText = "display:flex;gap:24px;align-items:flex-start";
  root.replaceChildren(status, row);

  const makeCanvas = (label: string) => {
    const card = document.createElement("section");
    const heading = document.createElement("h2");
    heading.textContent = label;
    const canvas = document.createElement("canvas");
    canvas.width = 128;
    canvas.height = 128;
    canvas.style.cssText = "display:block;width:128px;height:128px;background:#182033";
    canvas.setAttribute("aria-label", label);
    card.append(heading, canvas);
    row.append(card);
    return canvas;
  };
  const gemCanvas = makeCanvas("Regular Gem · 128px");
  const customCanvas = makeCanvas("Custom Three scene · 128px");

  let successfulWebGLContexts = 0;
  let sharedGL: WebGLRenderingContext | WebGL2RenderingContext | null = null;
  let sharedWebGLCanvas: HTMLCanvasElement | null = null;
  const prototype = HTMLCanvasElement.prototype as unknown as { getContext: (...args: unknown[]) => unknown };
  const originalGetContext = prototype.getContext;
  prototype.getContext = function (type: unknown, ...args: unknown[]) {
    const context = originalGetContext.call(this, type, ...args);
    if (typeof type === "string" && /^webgl(?:2)?$/.test(type) && context) {
      successfulWebGLContexts += 1;
      sharedGL = context as WebGLRenderingContext | WebGL2RenderingContext;
      sharedWebGLCanvas = this as HTMLCanvasElement;
    }
    return context;
  };

  let gemPaints = 0;
  let resolvePaint: (() => void) | null = null;
  const waitForGemPaint = (previous: number) => new Promise<void>((resolve, reject) => {
    const check = () => {
      if (gemPaints > previous) {
        clearTimeout(timeout);
        resolve();
      } else resolvePaint = check;
    };
    const timeout = setTimeout(() => reject(new Error("regular Gem did not paint")), 5000);
    check();
  });
  const gemProps = { gem: "azure", size: 128, state: "idle", live: true } as const;
  const firstPaint = waitForGemPaint(0);
  if (!gemEngine.mount(gemCanvas, gemProps, () => {
    gemPaints += 1;
    const notify = resolvePaint;
    resolvePaint = null;
    notify?.();
  })) throw new Error("GemEngine failed to mount its regular Gem");
  await firstPaint;

  const output = customCanvas.getContext("2d");
  if (!output) throw new Error("custom output canvas has no 2D context");
  const alphaPixels = (canvas: HTMLCanvasElement) => {
    const context = canvas.getContext("2d");
    if (!context) return 0;
    const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
    let count = 0;
    for (let index = 3; index < data.length; index += 4) if (data[index] > 0) count += 1;
    return count;
  };
  const scene = new Scene();
  const material = new MeshBasicMaterial({ color: 0xf1ad4b });
  const box = new Mesh(new BoxGeometry(1, 1, 1), material);
  scene.add(box);
  const camera = new PerspectiveCamera(32, 1, 0.01, 100);
  camera.position.set(0, 0, 3);
  camera.lookAt(0, 0, 0);
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld(true);
  const cameraBefore = {
    projection: camera.projectionMatrix.elements.slice(),
    world: camera.matrixWorld.elements.slice(),
  };

  const activeGL = sharedGL as WebGLRenderingContext | WebGL2RenderingContext | null;
  const activeWebGLCanvas = sharedWebGLCanvas as HTMLCanvasElement | null;
  if (!activeGL || !activeWebGLCanvas) throw new Error("Gem render did not create its WebGL context");
  const snapshot = () => ({
    framebuffer: activeGL.getParameter(activeGL.FRAMEBUFFER_BINDING),
    viewport: Array.from(activeGL.getParameter(activeGL.VIEWPORT) as Int32Array),
    scissor: Array.from(activeGL.getParameter(activeGL.SCISSOR_BOX) as Int32Array),
    scissorTest: activeGL.isEnabled(activeGL.SCISSOR_TEST),
    clearColor: Array.from(activeGL.getParameter(activeGL.COLOR_CLEAR_VALUE) as Float32Array),
  });
  let stateProbeRenderer: WebGLRenderer | null = null;
  const snapshotRenderer = () => {
    if (!stateProbeRenderer) throw new Error("custom scene did not receive the shared renderer");
    return {
      target: stateProbeRenderer.getRenderTarget() === null,
      cubeFace: stateProbeRenderer.getActiveCubeFace(),
      mipLevel: stateProbeRenderer.getActiveMipmapLevel(),
      viewport: stateProbeRenderer.getViewport(new Vector4()).toArray(),
      scissor: stateProbeRenderer.getScissor(new Vector4()).toArray(),
      scissorTest: stateProbeRenderer.getScissorTest(),
      clearColor: stateProbeRenderer.getClearColor(new Color()).getHexString(),
      clearAlpha: stateProbeRenderer.getClearAlpha(),
      autoClear: stateProbeRenderer.autoClear,
      autoClearColor: stateProbeRenderer.autoClearColor,
      autoClearDepth: stateProbeRenderer.autoClearDepth,
      autoClearStencil: stateProbeRenderer.autoClearStencil,
      outputColorSpace: stateProbeRenderer.outputColorSpace,
      toneMapping: stateProbeRenderer.toneMapping,
    };
  };
  const changedTarget = new WebGLRenderTarget(4, 4);
  box.onAfterRender = (activeRenderer) => { stateProbeRenderer = activeRenderer; };
  const stateBeforeGL = snapshot();
  gemEngineMascotBackend.render(scene, camera, output, customCanvas, 128, 128);
  const customScenePixels = alphaPixels(customCanvas);
  const stateBeforeRendererMutation = snapshotRenderer();
  const stateBeforeRendererMutationGL = snapshot();
  box.onAfterRender = (activeRenderer) => {
    activeRenderer.setViewport(3, 5, 7, 9);
    activeRenderer.setScissor(11, 13, 17, 19);
    activeRenderer.setScissorTest(false);
    activeRenderer.setRenderTarget(changedTarget);
    activeRenderer.setClearColor(0xff00ff, 0.42);
    activeRenderer.autoClear = true;
    activeRenderer.autoClearColor = true;
    activeRenderer.autoClearDepth = true;
    activeRenderer.autoClearStencil = true;
    activeRenderer.outputColorSpace = LinearSRGBColorSpace;
    activeRenderer.toneMapping = ACESFilmicToneMapping;
  };
  gemEngineMascotBackend.render(scene, camera, output, customCanvas, 128, 128);
  const stateAfterRendererMutation = snapshotRenderer();
  const stateAfterRendererMutationGL = snapshot();
  const rendererStateRestored = JSON.stringify(stateAfterRendererMutation) === JSON.stringify(stateBeforeRendererMutation)
    && JSON.stringify(stateAfterRendererMutationGL) === JSON.stringify(stateBeforeRendererMutationGL)
    && JSON.stringify(stateBeforeRendererMutationGL) === JSON.stringify(stateBeforeGL);
  const cameraUnchanged = JSON.stringify(cameraBefore) === JSON.stringify({
    projection: camera.projectionMatrix.elements,
    world: camera.matrixWorld.elements,
  });

  const emptyScene = new Scene();
  gemEngineMascotBackend.render(emptyScene, camera, output, customCanvas, 128, 128);
  const emptyScenePixels = alphaPixels(customCanvas);
  gemEngineMascotBackend.render(scene, camera, output, customCanvas, 128, 128);
  const customScenePixelsAfterRedraw = alphaPixels(customCanvas);
  const gemPixels = alphaPixels(gemCanvas);

  const lossExtension = activeGL.getExtension("WEBGL_lose_context");
  if (!lossExtension) throw new Error("WEBGL_lose_context is unavailable in this browser");
  const result: Record<string, unknown> = {
    status: "render-proof-passed",
    labels: [gemCanvas.getAttribute("aria-label"), customCanvas.getAttribute("aria-label")],
    successfulWebGLContexts,
    gemPixels,
    customScenePixels,
    emptyScenePixels,
    customScenePixelsAfterRedraw,
    noStalePixels: emptyScenePixels === 0 && customScenePixelsAfterRedraw > 0,
    rendererStateRestored,
    cameraUnchanged,
    physicalSize: [customCanvas.width, customCanvas.height],
  };
  (window as Window & { __gemBackendRenderResult?: Record<string, unknown> }).__gemBackendRenderResult = result;
  status.textContent = `Render proof passed · ${successfulWebGLContexts} WebGL context · Gem ${gemPixels} px · custom ${customScenePixels} px · stale ${emptyScenePixels}`;
  await new Promise<void>((resolve) => {
    (window as Window & { __gemBackendCapture?: () => void }).__gemBackendCapture = resolve;
  });
  const lost = new Promise<void>((resolve, reject) => {
    activeWebGLCanvas.addEventListener("webglcontextlost", () => resolve(), { once: true });
    setTimeout(() => reject(new Error("WebGL context loss event did not arrive")), 3000);
  });
  lossExtension.loseContext();
  await lost;
  let lostError = "";
  try {
    gemEngineMascotBackend.render(scene, camera, output, customCanvas, 128, 128);
  } catch (error) {
    lostError = error instanceof Error ? error.message : String(error);
  }
  const contextLossHandled = /context is lost/.test(lostError) && alphaPixels(customCanvas) === 0;
  const restored = new Promise<boolean>((resolve) => {
    activeWebGLCanvas.addEventListener("webglcontextrestored", () => resolve(true), { once: true });
    setTimeout(() => resolve(false), 1200);
  });
  lossExtension.restoreContext();
  const contextRestored = await restored;
  if (contextRestored) {
    await waitForGemPaint(gemPaints);
    gemEngineMascotBackend.render(scene, camera, output, customCanvas, 128, 128);
  }

  changedTarget.dispose();
  Object.assign(result, { status: "passed", contextLossHandled, contextRestored, lostError });
  if (successfulWebGLContexts !== 1 || gemPixels === 0 || customScenePixels === 0
    || emptyScenePixels !== 0 || customScenePixelsAfterRedraw === 0 || !rendererStateRestored || !cameraUnchanged
    || !contextLossHandled) {
    throw new Error(`Gem shared-renderer fixture assertions failed: ${JSON.stringify(result)}`);
  }
  status.textContent = `Passed · one WebGL context · no stale pixels · loss fallback ${contextLossHandled} · restore event ${contextRestored}`;
  (window as Window & { __gemBackendResult?: Record<string, unknown> }).__gemBackendResult = result;
  return result;
}

const root = document.querySelector<HTMLElement>("#fixture");
if (!root) throw new Error("Gem backend fixture root is missing");
void runGemBackend1674Fixture(root).catch((error: unknown) => {
  const message = error instanceof Error ? error.message : String(error);
  const status = document.querySelector<HTMLElement>("#gem-backend-status");
  if (status) status.textContent = `Failed · ${message}`;
  (window as Window & { __gemBackendError?: string }).__gemBackendError = message;
  throw error;
});
