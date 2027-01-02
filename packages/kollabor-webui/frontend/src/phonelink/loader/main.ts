// The browser loader fetches and verifies the signed app from the computer.
// Store builds replace that path at compile time with the app bundled in Tauri.
import { AppRefused, verifyFile, verifyManifest, type AppManifest } from "../app-verify";
import { hostFingerprint, phoneIdentity, PhoneTransport } from "../phone-transport";
import {
  appTooOldMessage,
  detectStorePlatform,
  hostTooOldMessage,
  storeUpdateUrl,
  type VersionGateResult,
} from "../version-gate";
import {
  appRelink,
  notifyPhoneAppLinkState,
  setPhoneAppLinkBridge,
} from "./app-shell";
import { erasePhoneData, OFFLINE_UNPAIR_MESSAGE } from "../erase";

const DB = "kollab-phonelink-app";
type Stored = { host: string; manifest: AppManifest & { protocol: string }; files: Record<string, Uint8Array> };

const shell = document.getElementById("kollab-phone-shell")!;
const text = (tag: string, value: string, style = "") => {
  const el = document.createElement(tag);
  el.textContent = value;
  el.style.cssText = style;
  return el;
};

function screen(
  message: string,
  extra: {
    code?: string;
    fingerprint?: string;
    retry?: boolean;
    alert?: boolean;
    actionUrl?: string;
    link?: HTMLElement | null;
    unpair?: boolean;
  } = {},
) {
  // The phone tries to connect every few seconds. Only an error or a pairing code closes the question whether to unpair (#3684).
  if (shell.querySelector("[data-question]") && !extra.alert && !extra.code) return;
  const box = text("main", "", "min-height:100dvh;display:grid;place-content:center;justify-items:center;gap:16px;padding:24px;text-align:center");
  box.append(text("h1", "Kollab", "font-size:18px;margin:0"));
  const p = text("p", message, "max-width:320px;margin:0;font-size:14px;color:#aab0b8");
  p.setAttribute("role", extra.alert ? "alert" : "status");
  box.append(p);
  if (extra.link) box.append(extra.link);
  if (extra.code) {
    box.append(text("small", "Pairing Code", "color:#aab0b8"));
    box.append(text("strong", extra.code, "font:600 24px ui-monospace,monospace;letter-spacing:.08em"));
  }
  if (extra.fingerprint) {
    box.append(text("small", "Your Computer's Fingerprint", "color:#aab0b8"));
    box.append(text("strong", extra.fingerprint, "font:600 15px ui-monospace,monospace;letter-spacing:.05em"));
    box.append(text("small", "Both screens should show the same code and fingerprint.", "color:#aab0b8;max-width:300px"));
  }
  if (extra.actionUrl) {
    const action = document.createElement("a");
    action.textContent = "Update Kollab";
    action.href = extra.actionUrl;
    action.target = "_blank";
    action.rel = "noopener noreferrer";
    action.style.cssText =
      "display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:10px 18px;border-radius:8px;background:#e8eaed;color:#101215;font-weight:600;font-size:14px;text-decoration:none";
    box.append(action);
  }
  if (extra.retry) {
    const relink = appRelink();
    if (relink) {
      const scan = text(
        "button",
        "Scan QR Code",
        "min-height:44px;padding:10px 18px;border-radius:8px;border:1px solid #e8eaed;background:#e8eaed;color:#101215;font-weight:600;font-size:14px",
      );
      scan.onclick = relink;
      box.append(scan);
    }
    const button = text("button", "Try Again", "min-height:44px;padding:10px 18px;border-radius:8px;border:1px solid #8a9099;background:none;color:inherit;font-size:14px");
    button.onclick = () => location.reload();
    box.append(button);
  }
  if (extra.unpair) {
    const unpair = text("button", "Unpair This Phone", "min-height:44px;padding:10px 18px;border-radius:8px;border:0;background:none;color:oklch(0.704 0.191 22.2);font-size:14px");
    unpair.onclick = () => confirmOfflineUnpair(() => screen(message, extra));
    box.append(unpair);
  }
  shell.replaceChildren(box);
}

// Offline at launch the app stays unmounted (#2147), so unpair (#2156) lives on this screen.
function confirmOfflineUnpair(back: () => void) {
  const box = text("main", "", "min-height:100dvh;display:grid;place-content:center;justify-items:center;gap:16px;padding:24px;text-align:center");
  box.dataset.question = "unpair";
  box.append(text("h1", "Unpair This Phone?", "font-size:18px;margin:0"));
  const note = text("p", OFFLINE_UNPAIR_MESSAGE, "max-width:320px;margin:0;font-size:14px;color:#aab0b8");
  note.setAttribute("role", "alert");
  const erase = text("button", "Unpair This Phone", "min-height:44px;padding:10px 18px;border-radius:8px;border:0;background:oklch(0.704 0.191 22.2);color:#101215;font-weight:600;font-size:14px") as HTMLButtonElement;
  const cancel = text("button", "Cancel", "min-height:44px;padding:10px 18px;border-radius:8px;border:1px solid #8a9099;background:none;color:inherit;font-size:14px") as HTMLButtonElement;
  erase.onclick = async () => {
    erase.disabled = cancel.disabled = true;
    try {
      await erasePhoneData(false);
    } catch (error) {
      screen(error instanceof Error ? error.message : String(error), { retry: true, alert: true, unpair: true });
    }
  };
  cancel.onclick = () => {
    box.remove();
    back();
  };
  box.append(note, erase, cancel);
  shell.replaceChildren(box);
}

// The app ends where the line starts, whatever height the line wraps to. Its height changes when the app's fonts load or the phone rotates.
const fit = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(([entry]) => {
  document.documentElement.style.setProperty("--kollab-phone-line", `${entry.target.getBoundingClientRect().height}px`);
});
// It is a part of the line, so it applies only while a line shows.
const fitStyle = document.createElement("style");
// With the keyboard open iOS scrolls the page up, and the line at its bottom ends right above the keyboard (#3414).
fitStyle.textContent = `
  #root > div { height: min(var(--visual-viewport-height, 100dvh), 100dvh - var(--kollab-phone-line, 36px) - var(--visual-viewport-offset-top, 0px)); }
  [data-sidebar="sidebar"][data-mobile="true"] { bottom: calc(var(--kollab-phone-line, 36px) + 0.5rem); }
`;

function banner(message: string, relink: (() => void) | null = null, link: HTMLElement | null = null) {
  fit?.disconnect();
  if (!message) return shell.replaceChildren();
  const bar = text("div", "", "position:fixed;left:0;right:0;bottom:0;display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:8px 12px;padding:8px 16px max(8px,env(safe-area-inset-bottom));font-size:13px;background:#5a4300;color:#fff;z-index:2147483647;box-sizing:border-box");
  bar.className = "kollab-phone-banner";
  const status = text("span", message, relink ? "" : "text-align:center");
  status.setAttribute("role", "status");
  status.className = "kollab-phone-banner-message";
  bar.append(fitStyle, status);
  if (link) bar.append(link);
  if (relink) {
    const scan = text("button", relink === demoPairAction ? "Pair a Computer" : "Scan QR Code", "flex:none;min-height:44px;padding:8px 16px;border-radius:8px;border:0;background:#fff;color:#101215;font-weight:600;font-size:13px");
    scan.onclick = relink;
    if (relink === demoPairAction) scan.setAttribute("aria-label", "Pair a Computer");
    bar.append(scan);
  }
  shell.replaceChildren(bar);
  fit?.observe(bar);
}

/** What has no connection: the phone, the relay or the computer (#2173). */
function connectionText(transport: PhoneTransport | null) {
  if (transport?.trouble === "pairing") return "This phone's pairing no longer works. Unpair it, then pair it again.";
  if (transport?.trouble === "expired") return "This QR code expired before approval. Create a new one on your computer.";
  if (!navigator.onLine) return "No internet on this phone.";
  if (transport?.trouble === "relay") return `Can't reach ${transport.relayHost}. Trying again…`;
  if (transport?.trouble === "computer") return "Your computer is offline or asleep.";
  return "Reconnecting to your computer…"; // it just dropped: the next try tells
}

/** The page that says whether kollabor.ai works. It does not run on kollabor.ai's servers (#3528). */
function statusLink(transport: PhoneTransport | null) {
  if (!navigator.onLine || transport?.trouble !== "relay" || transport.relayHost !== "kollabor.ai") return null;
  const link = text("a", "See Status", "display:inline-flex;align-items:center;min-height:44px;padding:0 8px;color:#fff;font-size:inherit;text-decoration:underline;text-underline-offset:3px") as HTMLAnchorElement;
  link.href = "https://kollaborai.github.io/status/";
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function demoPairAction() {
  location.replace("./index.html?relink=1");
}

// The computer is not answering. That is also all a phone sees after its link was
// removed there, so inside the phone app the wait offers the link screen (#1967).
const reconnecting = () =>
  banner("Reconnecting to your computer… Keep Kollab running there.", appRelink());

function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open(DB, 1);
    open.onupgradeneeded = () => open.result.createObjectStore("app");
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}
async function readStored(host: string): Promise<Stored | null> {
  try {
    const db = await database();
    try {
      const value = await new Promise<Stored | undefined>((resolve, reject) => {
        const tx = db.transaction("app");
        const get = tx.objectStore("app").get("current");
        get.onsuccess = () => resolve(get.result);
        get.onerror = () => reject(get.error);
      });
      return value && value.host === host ? value : null;
    } finally {
      db.close?.();
    }
  } catch {
    return null;
  }
}
async function writeStored(value: Stored) {
  try {
    const db = await database();
    try {
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction("app", "readwrite");
        const put = tx.objectStore("app").put(value, "current");
        if ("oncomplete" in tx) {
          tx.oncomplete = () => resolve();
          tx.onerror = tx.onabort = () => reject(tx.error ?? put.error);
        } else {
          put.onsuccess = () => resolve();
          put.onerror = () => reject(put.error);
        }
      });
    } finally {
      db.close?.();
    }
  } catch { /* The app still runs this time; it is fetched again next launch. */ }
}

async function download(transport: PhoneTransport, path: string, limit: number, progress?: (size: number) => void) {
  const bytes = new Uint8Array(limit);
  let offset = 0;
  // Cap failures across the whole file, including responses that made progress.
  let failures = 0;
  for (;;) {
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
    // A new response starts at byte zero. Retain and compare the prefix already received.
    let replayed = 0;
    try {
      const response = await transport.fetch(path);
      if (!response.ok) {
        await response.body?.cancel();
        throw new Error("Your computer could not send the app.");
      }
      if (!response.body) return bytes.subarray(0, offset);
      reader = response.body.getReader();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) {
          if (replayed < offset) throw new Error("Your computer sent an incomplete app.");
          return bytes.subarray(0, offset);
        }
        const skip = Math.min(value.byteLength, offset - replayed);
        for (let i = 0; i < skip; i++) {
          if (value[i] !== bytes[replayed + i]) throw new AppRefused("The app from your computer changed during download. Nothing was run.");
        }
        replayed += skip;
        const fresh = value.subarray(skip);
        if (offset + fresh.byteLength > bytes.byteLength) {
          await reader.cancel();
          throw new AppRefused("The app from your computer was refused: it is too large. Nothing was run.");
        }
        bytes.set(fresh, offset);
        offset += fresh.byteLength;
        replayed += fresh.byteLength;
        if (fresh.byteLength) progress?.(offset);
      }
    } catch (error) {
      if (error instanceof AppRefused || ++failures > 3) throw error;
    } finally {
      reader?.releaseLock();
    }
  }
}

/** The computer's current app, verified; or the copy already on this phone when it is still the same. */
async function trustedApp(
  transport: PhoneTransport,
  host: string,
  stored: Stored | null,
  options: { background?: boolean } = {},
): Promise<Stored> {
  const manifestResponse = await transport.fetch("/phone-app/manifest.json");
  if (!manifestResponse.ok) {
    await manifestResponse.body?.cancel();
    throw new Error("Your computer could not send the app.");
  }
  const manifest = await verifyManifest(
    await manifestResponse.json(),
    host,
    stored?.manifest.serial ?? 0,
  );
  if (stored && stored.manifest.bundle === manifest.bundle) {
    if (options.background) return stored;
    try {
      return await recheck(stored, host);
    } catch (error) {
      if (!(error instanceof AppRefused)) throw error; // damaged here: fetch it again below
    }
  }
  if (!options.background) {
    screen("Getting Kollab from your computer. This only takes a moment…");
  }
  const files: Record<string, Uint8Array> = {};
  const eager = manifest.files.filter((entry) =>
    entry.name === "phone-app.js.gz" || entry.name === "phone-app.css" || entry.name === "phone-app.css.gz",
  );
  const total = eager.reduce((sum, entry) => sum + entry.size, 0);
  let completed = 0;
  for (const entry of eager) {
    files[entry.name] = await download(transport, "/phone-app/" + entry.name, entry.size, options.background ? undefined : (size) => {
      screen(`Getting Kollab from your computer… ${total ? Math.floor((completed + size) * 100 / total) : 100}%`);
    });
    completed += entry.size;
    await verifyFile(manifest, entry.name, files[entry.name]);
  }
  const next = { host, manifest: manifest as Stored["manifest"], files };
  await writeStored(next);
  return next;
}

/** Stored bytes are checked again at every launch, not trusted because they are local. */
async function recheck(stored: Stored, host: string): Promise<Stored> {
  const manifest = await verifyManifest(stored.manifest, host);
  for (const entry of manifest.files) {
    const bytes = stored.files[entry.name];
    if (bytes) await verifyFile(manifest, entry.name, bytes);
  }
  if (!stored.files["phone-app.js.gz"] || (!stored.files["phone-app.css"] && !stored.files["phone-app.css.gz"]))
    throw new AppRefused("the saved app is incomplete");
  return stored;
}

async function gunzip(bytes: Uint8Array): Promise<ArrayBuffer> {
  const stream = new Blob([bytes as BlobPart]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).arrayBuffer();
}

function moduleName(from: string, specifier: string): string {
  return new URL(specifier, `https://phone.invalid/${from}`).pathname.slice(1);
}

async function run(stored: Stored, transport: PhoneTransport) {
  if (typeof DecompressionStream === "undefined")
    throw new Error("This browser is too old to open Kollab. Update it and try again.");
  const urls = new Map<string, string>();
  const modulePromises = new Map<string, Promise<string>>();
  async function moduleBytes(name: string): Promise<Uint8Array> {
    const manifestName = name === "phone-app.js" ? "phone-app.js.gz" : name;
    let bytes = stored.files[manifestName];
    if (!bytes) {
      const entry = stored.manifest.files.find((file) => file.name === manifestName);
      if (!entry) throw new AppRefused(`the app module ${manifestName} is not signed`);
      bytes = await download(transport, "/phone-app/" + manifestName, entry.size);
      await verifyFile(stored.manifest, manifestName, bytes);
      stored.files[manifestName] = bytes;
      await writeStored(stored);
    }
    return name === "phone-app.js" ? new Uint8Array(await gunzip(bytes)) : bytes;
  }
  async function moduleUrl(name: string): Promise<string> {
    const existing = urls.get(name);
    if (existing) return existing;
    const pending = modulePromises.get(name);
    if (pending) return pending;
    const building = (async () => {
      const source = new TextDecoder().decode(await moduleBytes(name));
      const imports = [...source.matchAll(/\b(?:import|export)(?!\s*\()\s*(?:[^;"']*?\s*from\s*)?["']([^"']+\.js)["']/g)]
        .map((match) => match[1]!)
        .filter((specifier) => specifier.startsWith("."));
      const replacements = new Map<string, string>();
      for (const specifier of imports) replacements.set(specifier, await moduleUrl(moduleName(name, specifier)));
      let code = source;
      for (const [specifier, url] of replacements) {
        code = code.replaceAll(`"${specifier}"`, JSON.stringify(url)).replaceAll(`'${specifier}'`, JSON.stringify(url));
      }
      code = code.replace(/\bimport\((['"])([^'"]+\.js)\1\)/g, (_match, _quote: string, specifier: string) =>
        `globalThis.__KOLLAB_PHONE_IMPORT__(${JSON.stringify(specifier)}, ${JSON.stringify(name)})`,
      );
      const url = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
      urls.set(name, url);
      return url;
    })();
    modulePromises.set(name, building);
    return building;
  }
  const moduleLoader = async (specifier: string, from: string) => {
    const name = moduleName(from, specifier);
    return import(/* @vite-ignore */ await moduleUrl(name));
  };
  (globalThis as typeof globalThis & { __KOLLAB_PHONE_IMPORT__?: typeof moduleLoader }).__KOLLAB_PHONE_IMPORT__ = moduleLoader;
  const style = document.createElement("style");
  const cssBytes = stored.files["phone-app.css.gz"]
    ? new Uint8Array(await gunzip(stored.files["phone-app.css.gz"]))
    : (stored.files["phone-app.css"] ?? new Uint8Array());
  style.textContent = new TextDecoder().decode(cssBytes);
  document.head.append(style);
  const element = document.createElement("script");
  element.type = "module";
  const scriptUrl = await moduleUrl("phone-app.js");
  try {
    await new Promise<void>((resolve, reject) => {
      element.onload = () => resolve();
      element.onerror = () => reject(
        new Error("Kollab's signed phone app could not start. Refresh this page and retry."),
      );
      element.src = scriptUrl;
      document.head.append(element);
    });
  } finally {
    URL.revokeObjectURL(scriptUrl);
  }
  await appDrawn(document.getElementById("root"), "Kollab's phone app did not render. Refresh this page and retry.");
}

/** Waits until the app is on the page. Its script only starts the drawing, which a busy phone finishes later (#3407). */
async function appDrawn(root: HTMLElement | null, failure: string): Promise<void> {
  const end = Date.now() + 10_000;
  while (!root?.querySelector(":scope > *")) {
    if (Date.now() > end) throw new Error(failure);
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

async function loadBundledPhoneApp(root: HTMLElement | null): Promise<void> {
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "./dist/phonelink/app/phone-app.css";
  await new Promise<void>((resolve, reject) => {
    style.onload = () => resolve();
    style.onerror = () => reject(new Error("Kollab's bundled phone app styles could not load. Refresh and retry."));
    document.head.append(style);
  });

  const script = document.createElement("script");
  script.type = "module";
  await new Promise<void>((resolve, reject) => {
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Kollab's bundled phone app could not start. Refresh and retry."));
    script.src = "./dist/phonelink/app/phone-app.js";
    document.head.append(script);
  });
  await appDrawn(root, "Kollab's bundled phone app did not render. Refresh and retry.");
}

async function main() {
  let activeTransport: PhoneTransport | null = null;
  let failureEvent: "load_failure" | "render_failure" = "load_failure";
  // Set once a failure is on screen; later transport states must not repaint over it (#1798).
  let failed = false;
  try {
    const identity = await phoneIdentity();
    const fingerprint = await hostFingerprint(identity.host);
    let running = false;
    let lastTransportState = "";
    const transport = new PhoneTransport(identity, (state, code) => {
      lastTransportState = state;
      if (failed) return;
      if (running) return state === "offline" || state === "connecting" ? reconnecting() : banner(
        state === "temporary" ? "Connected for this window. Browser storage is unavailable, so this link cannot be remembered." : "");
      screen(
        state === "approval" ? "Approve this phone in PhoneLink on your computer. Check that the codes match." : "Connecting to your Kollab computer…",
        { code, fingerprint },
      );
    });
    activeTransport = transport;
    window.addEventListener("pagehide", () => transport.reportDiagnostic("pagehide"), { once: true });
    document.addEventListener("freeze", () => transport.reportDiagnostic("freeze"));
    document.addEventListener("visibilitychange", () => {
      const visible = document.visibilityState !== "hidden";
      void transport.reportDiagnostic(visible ? "visibility_visible" : "visibility_hidden");
      if (visible) void transport.wake?.();
    });
    window.addEventListener("online", () => {
      void transport.reportDiagnostic("online");
      void transport.wake?.();
    });
    window.addEventListener("offline", () => transport.reportDiagnostic("offline"));
    window.addEventListener("error", () => transport.reportDiagnostic("runtime_error"));
    window.addEventListener("unhandledrejection", () =>
      transport.reportDiagnostic("unhandled_rejection"),
    );

    const stored = await readStored(identity.host);
    let verifiedStored: Stored | null = null;
    let cacheFailure: AppRefused | null = null;
    if (stored) {
      try {
        verifiedStored = await recheck(stored, identity.host);
      } catch (error) {
        if (!(error instanceof AppRefused)) throw error;
        cacheFailure = error;
      }
    }

    if (verifiedStored) {
      // Cache-first instant boot (#2057): mount the verified local copy immediately
      // while connecting and checking for signed updates in the background.
      transport.installFetch();
      (window as Window & { __KOLLAB_PHONE_CALL__?: typeof transport.callPacket }).__KOLLAB_PHONE_CALL__ =
        transport.callPacket.bind(transport);
      running = true;
      reconnecting();
      const cached = verifiedStored;
      void (async () => {
        try {
          await transport.connect();
          if (failed) return;
          if (lastTransportState !== "temporary") banner("");
          // Save a verified update for the next launch.
          await trustedApp(transport, identity.host, cached, { background: true });
        } catch (error) {
          if (error instanceof AppRefused) {
            failed = true;
            activeTransport?.reportDiagnostic("load_failure");
            screen(error.message, { retry: true, alert: true });
            return;
          }
        }
      })();
      failureEvent = "render_failure";
      await run(cached, transport);
    } else {
      let app: Stored;
      try {
        await transport.connect();
        app = await trustedApp(transport, identity.host, stored);
      } catch (error) {
        if (cacheFailure && !(error instanceof AppRefused)) throw cacheFailure;
        throw error;
      }
      transport.installFetch();
      // The verified app uses the same authenticated phone session for audio.
      (window as Window & { __KOLLAB_PHONE_CALL__?: typeof transport.callPacket }).__KOLLAB_PHONE_CALL__ =
        transport.callPacket.bind(transport);
      running = true;
      banner("");
      failureEvent = "render_failure";
      await run(app, transport);
    }
  } catch (error) {
    failed = true;
    activeTransport?.reportDiagnostic(failureEvent);
    screen(error instanceof Error ? error.message : String(error), { retry: true, alert: true });
  }
}

async function storeMain() {
  document.getElementById("app")?.replaceChildren();
  const root = document.getElementById("root");
  if (root) root.hidden = true;
  let transport: PhoneTransport | null = null;
  let failed = false;
  let appLoading = false;
  let appLoaded = false;
  let connectionState = "connecting";

  const showConnecting = (code?: string, fingerprint?: string) => {
    if (root) root.hidden = true;
    screen("Connecting to your Kollab computer…", { code, fingerprint });
  };
  const showOffline = () => {
    if (appLoaded) {
      if (root) root.hidden = false;
      banner(connectionText(transport), null, statusLink(transport));
    } else {
      if (root) root.hidden = true;
      screen(connectionText(transport), { retry: true, unpair: true, link: statusLink(transport) });
    }
  };
  const showConnected = () => {
    if (root) root.hidden = false;
    if (connectionState === "temporary")
      banner("Connected for this window. Browser storage is unavailable, so this link cannot be remembered.");
    else banner("");
  };
  // The phone's own internet goes and comes back without a word from the transport.
  const internetChanged = () => {
    if (failed) return;
    if (connectionState === "offline" || connectionState === "connecting") showOffline();
    else if (appLoaded && navigator.onLine) showConnected();
    else if (appLoaded) showOffline();
  };
  const loadApp = async () => {
    if (appLoading || appLoaded || failed || !transport) return;
    appLoading = true;
    try {
      transport.installFetch();
      (window as Window & { __KOLLAB_PHONE_CALL__?: typeof transport.callPacket }).__KOLLAB_PHONE_CALL__ =
        transport.callPacket.bind(transport);
      await loadBundledPhoneApp(root);
      appLoaded = true;
      if (connectionState === "connected" || connectionState === "temporary") {
        showConnected();
      } else {
        showOffline();
      }
    } catch (error) {
      failed = true;
      transport?.reportDiagnostic("load_failure");
      if (root) root.hidden = true;
      screen(error instanceof Error ? error.message : String(error), { retry: true, alert: true });
    } finally {
      appLoading = false;
    }
  };

  try {
    const identity = await phoneIdentity();
    const fingerprint = await hostFingerprint(identity.host);
    const platform = detectStorePlatform(navigator.userAgent);
    const phoneTransport = new PhoneTransport(identity, (state, code, gate) => {
      connectionState = state;
      notifyPhoneAppLinkState();
      if (state === "version-gate" && gate) {
        failed = true;
        if (root) root.hidden = true;
        if (gate.outcome === "host-too-old") {
          screen(hostTooOldMessage(gate.kollabVersion), {
            retry: true,
            alert: true,
          });
        } else {
          screen(appTooOldMessage, {
            actionUrl: storeUpdateUrl(platform),
            alert: true,
          });
        }
        return;
      }
      if (failed) return;
      if (state === "approval") {
        if (root) root.hidden = true;
        screen(
          "Approve this phone in PhoneLink on your computer. Check that the codes match.",
          { code, fingerprint },
        );
        return;
      }
      if (state === "connecting") {
        if (appLoaded || phoneTransport.trouble) showOffline();
        else showConnecting();
        return;
      }
      if (state === "offline") {
        showOffline();
        return;
      }
      if (state === "connected" || state === "temporary") {
        if (appLoaded) showConnected();
        else void loadApp();
      }
    });
    transport = phoneTransport;
    setPhoneAppLinkBridge({
      getState: () => ({
        online: connectionState === "connected" || connectionState === "temporary",
        computer: {
          name: identity.computerName ?? null,
          lastSeen: Number.isSafeInteger(identity.lastSeen) ? identity.lastSeen! : null,
        },
      }),
      unpair: () => phoneTransport.unpair(),
      closeTransport: () => phoneTransport.close(),
    });
    window.addEventListener("pagehide", () => phoneTransport.reportDiagnostic("pagehide"), { once: true });
    document.addEventListener("freeze", () => phoneTransport.reportDiagnostic("freeze"));
    document.addEventListener("visibilitychange", () => {
      const visible = document.visibilityState !== "hidden";
      phoneTransport.reportDiagnostic(visible ? "visibility_visible" : "visibility_hidden");
      if (visible) phoneTransport.wake?.();
    });
    window.addEventListener("online", () => {
      phoneTransport.reportDiagnostic("online");
      phoneTransport.wake?.();
      internetChanged();
    });
    window.addEventListener("offline", () => {
      phoneTransport.reportDiagnostic("offline");
      internetChanged();
    });
    window.addEventListener("error", () => phoneTransport.reportDiagnostic("runtime_error"));
    window.addEventListener("unhandledrejection", () =>
      phoneTransport.reportDiagnostic("unhandled_rejection"),
    );

    showConnecting();
    void phoneTransport.connect().catch(() => {
      if (!failed) {
        showOffline();
      }
    });
  } catch (error) {
    failed = true;
    transport?.reportDiagnostic("load_failure");
    if (root) root.hidden = true;
    screen(error instanceof Error ? error.message : String(error), { retry: true, alert: true });
  }
}

async function demoMain() {
  document.getElementById("app")?.replaceChildren();
  const root = document.getElementById("root");
  if (root) root.hidden = true;
  shell.replaceChildren();
  document.documentElement.classList.add("kollab-phone-demo");
  const layout = document.createElement("style");
  layout.textContent = `
    .kollab-phone-demo .kollab-phone-banner { padding-left: 16px; padding-right: 16px; }
    .kollab-phone-demo .kollab-phone-banner-message { max-width: 100%; text-align: center; }
    @media (max-width: 520px) {
      .kollab-phone-demo .kollab-phone-banner { flex-direction: column; gap: 4px; }
    }
  `;
  document.head.append(layout);

  try {
    const { DEMO_BANNER_TEXT, DemoTransport } = await import("../demo/transport");
    const showDemoBanner = () => banner(DEMO_BANNER_TEXT, demoPairAction);
    const transport = new DemoTransport(location.origin, showDemoBanner);
    transport.install(window);
    showDemoBanner();
    await loadBundledPhoneApp(root);
    if (root) root.hidden = false;
  } catch (error) {
    if (root) root.hidden = true;
    screen(error instanceof Error ? error.message : String(error), { retry: true, alert: true });
  }
}

if (__KOLLAB_STORE_BUILD__) {
  if (new URLSearchParams(location.search).has("demo")) void demoMain();
  else void storeMain();
}
else void main();
