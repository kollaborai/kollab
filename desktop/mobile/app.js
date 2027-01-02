// The phone app's start page (#369): link this phone by scanning or pasting the PhoneLink QR link,
// then hand the webview to the loader. Later launches go straight to the saved directory.
import { launchDirectory, parseInvite } from "./invite.js";

const DIRECTORY = "kollab.phone.directory";
const AI_CONSENT = "kollab.phone.ai-consent";
const NOT_PHONELINK = "This is not a PhoneLink link. Copy it from Settings\u00a0→\u00a0PhoneLink on your computer.";
const EXPIRED = "This QR code has expired. Create a new one on your computer.";

const root = document.getElementById("app");
const scanner = (command, args) => window.__TAURI_INTERNALS__.invoke("plugin:barcode-scanner|" + command, args);
const storeBuild = document.documentElement.dataset.storeBuild === "true";

// App Store Review Guideline 5.1.2(i): a person agrees before anything they write can reach an AI provider.
let agreed = !storeBuild;
try { agreed ||= localStorage.getItem(AI_CONSENT) === "1"; } catch { /* ask again */ }

let scanning = false;
let pendingInvite = null;
const OPENED_LINK = "kollab.phone.opened-link";

// What the Android back button does on this screen (MainActivity.kt asks). Nothing: the app goes to the background (#3401).
let back = null;
window.__KOLLAB_BACK__ = () => {
  const go = back;
  go?.();
  return !!go;
};

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function button(label, className, onClick) {
  const el = node("button", label, className);
  el.type = "button";
  el.onclick = onClick;
  return el;
}

function show(...children) {
  back = null;
  const main = node("main");
  main.append(...children);
  root.replaceChildren(main);
}

function linkScreen() {
  if (!agreed) return consentScreen();
  const leave = () => (hasLink() ? location.replace("./index.html") : startScreen());
  show(
    node("h1", "Kollab"),
    node("p", "Open Settings\u00a0→\u00a0PhoneLink on your computer, then scan its QR code."),
    button("Scan QR Code", "fill", startScan),
    button("Paste Link Instead", "link", () => pasteScreen()),
    ...(storeBuild ? [button("Back", "link", leave)] : [])
  );
  if (storeBuild) back = leave;
}

function startScreen() {
  if (!storeBuild) return linkScreen();
  show(
    node("h1", "Kollab"),
    node("p", "Pair a computer to run real agents, or try a sample workspace."),
    button("Pair a Computer", "fill", linkScreen),
    button("Try the Demo", "link", () => location.replace("./index.html?demo=1")),
    privacyLink()
  );
}

function consentScreen() {
  show(
    node("h1", "Where Your Messages Go"),
    node("p", "What you type, say and attach goes to your own computer. It is encrypted on the way."),
    node("p", "To get an answer, your computer sends it to the AI provider set up there, such as Anthropic, OpenAI or Google. That company's privacy policy then applies."),
    button("Agree and Continue", "fill", () => {
      agreed = true;
      try { localStorage.setItem(AI_CONSENT, "1"); } catch { /* asked again at the next launch */ }
      const invite = pendingInvite;
      pendingInvite = null;
      if (invite) void openInvite(invite);
      else linkScreen();
    }),
    button("Not Now", "link", () => { pendingInvite = null; startScreen(); }),
    privacyLink()
  );
  back = startScreen;
}

function privacyLink() {
  const link = node("a", "Privacy Policy");
  link.href = "https://kollabor.ai/privacy";
  link.target = "_blank";
  link.rel = "noreferrer";
  return link;
}

function pasteScreen(value = "", error = "") {
  const field = document.createElement("textarea");
  field.id = "link";
  field.value = value;
  field.setAttribute("aria-label", "PhoneLink link");
  field.setAttribute("autocapitalize", "off");
  field.setAttribute("autocomplete", "off");
  field.setAttribute("spellcheck", "false");
  if (error) field.className = "bad";
  const note = node("p", error, "err");
  note.setAttribute("role", "alert");
  show(
    node("h1", "Kollab"),
    node("p", "Paste the link from Settings\u00a0→\u00a0PhoneLink on your computer."),
    field,
    ...(error ? [note] : []),
    button("Link This Phone", "fill", () => openInvite(field.value)),
    button("Scan QR Code Instead", "link", startScan)
  );
  back = linkScreen;
}

function scanScreen() {
  document.documentElement.classList.add("scanning");
  const finder = node("div", "", "finder");
  finder.append(node("i"), node("i"), node("i"), node("i"));
  show(
    finder,
    node("p", "Point at the QR code in Settings\u00a0→\u00a0PhoneLink.", "hint"),
    button("Cancel", "over", cancelScan)
  );
  back = cancelScan;
}

function endScan() {
  scanning = false;
  document.documentElement.classList.remove("scanning");
}

async function startScan() {
  if (scanning) return; // a second tap while the camera starts
  scanning = true;
  try {
    let state = (await scanner("check_permissions")).camera;
    if (!scanning) return;
    if (state !== "granted") state = (await scanner("request_permissions")).camera;
    if (state !== "granted") throw new Error(state);
  } catch {
    if (!scanning) return;
    endScan();
    return pasteScreen();
  }
  if (!scanning) return;
  scanScreen();
  let result;
  try {
    result = await scanner("scan", { windowed: true, formats: ["QR_CODE"] });
  } catch {
    const cancelled = !scanning;
    endScan();
    if (!cancelled) pasteScreen();
    return;
  }
  if (!scanning) return;
  endScan();
  openInvite(result?.content ?? "");
}

async function cancelScan() {
  endScan();
  linkScreen();
  try { await scanner("cancel"); } catch { /* already stopped */ }
}

// A fresh online invite gets a small status check before leaving the link screen. Saved launches skip it:
// the bundled loader can start the phone's verified cached app while offline.
async function reachable(directory) {
  const controller = new AbortController();
  let cancelled = false;
  let timer;
  const cancel = () => {
    cancelled = true;
    controller.abort();
  };
  show(
    node("h1", "Kollab"),
    node("p", "Connecting to your Kollab computer…"),
    button("Cancel", "link", cancel)
  );
  back = cancel;
  try {
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => {
        controller.abort();
        reject(new Error("PhoneLink status request timed out"));
      }, 10000);
    });
    const response = await Promise.race([
      fetch(directory + "status", { mode: "cors", cache: "no-store", signal: controller.signal }),
      timeout,
    ]);
    if (!response.ok) return false;
    const body = await response.json();
    return body.protocol === "kollab-phonelink/1" && body.ready === true;
  } catch {
    return cancelled ? null : false;
  } finally {
    clearTimeout(timer);
  }
}

const cantReach = (directory) =>
  `Kollab can't reach ${new URL(directory).host}. Check this phone's internet connection, then try again.`;

// An invite that only its age rules out. A code is good for about five minutes.
function hasExpired(text) {
  const expires = Number(/[#&]expires=(\d+)/.exec(String(text ?? ""))?.[1]);
  return expires <= Date.now() / 1000 && !!parseInvite(text, expires - 1);
}

async function openInvite(text) {
  const invite = parseInvite(text, Date.now() / 1000);
  if (!invite && hasExpired(text)) return pasteScreen("", EXPIRED);
  if (!invite) return pasteScreen(String(text ?? "").trim(), NOT_PHONELINK);
  if (navigator.onLine !== false) {
    const reachableDirectory = await reachable(invite.directory);
    if (reachableDirectory === null) return pasteScreen(String(text).trim());
    if (!reachableDirectory) return pasteScreen(String(text).trim(), cantReach(invite.directory));
  }
  try { localStorage.setItem(DIRECTORY, invite.directory); } catch { /* the link still opens now */ }
  if (storeBuild) {
    history.replaceState(null, "", location.pathname + new URL(invite.url).hash);
    return startStoreLoader();
  }
  location.replace(invite.url);
}

function startStoreLoader() {
  back = null; // the page answers from here on (phonelink/android-back.ts)
  root.replaceChildren();
  const script = document.createElement("script");
  script.src = "./loader.js";
  script.onerror = () => linkScreen();
  document.head.append(script);
}

async function resume(directory) {
  location.replace(directory);
}

// The directory is saved before pairing starts, so it alone does not mean this phone has a link. The names are
// the ones in packages/kollabor-webui/frontend/src/phonelink/phone-transport.ts: a link, and a code that is still pairing.
function hasLink() {
  try {
    return !!(localStorage.getItem("kollab.phonelink.identity.v1") || sessionStorage.getItem("kollab.phonelink.pending.v1"));
  } catch {
    return false;
  }
}

function openedLink(link) {
  if (!parseInvite(link, Date.now() / 1000) && !hasExpired(link)) return;
  if (hasLink()) {
    window.__KOLLAB_APP__ ||= {};
    window.__KOLLAB_APP__.keptLink = true;
    window.dispatchEvent(new CustomEvent("kollab:kept-link"));
    return;
  }
  if (scanning) {
    endScan();
    void scanner("cancel").catch(() => {});
  }
  if (storeBuild && new URLSearchParams(location.search).has("demo")) {
    try { sessionStorage.setItem(OPENED_LINK, link); } catch { return; }
    location.replace("./index.html");
    return;
  }
  if (!agreed) {
    pendingInvite = link;
    consentScreen();
  } else {
    void openInvite(link);
  }
}

// The app leaves the link in the session storage and sends the event. A link that started the app is there before this
// script runs, and nobody hears its event.
function takeOpenedLink() {
  let link = null;
  try {
    link = sessionStorage.getItem(OPENED_LINK);
    sessionStorage.removeItem(OPENED_LINK);
  } catch { /* no link */ }
  if (link) openedLink(link);
}
window.addEventListener("kollab:opened-link", takeOpenedLink);

let saved = null;
try { saved = localStorage.getItem(DIRECTORY); } catch { /* no saved directory */ }
const directory = launchDirectory(saved, location.search);
const query = new URLSearchParams(location.search);
if (storeBuild && query.has("demo")) startStoreLoader();
else if (storeBuild && query.has("relink")) linkScreen();
else if (storeBuild && ((directory && hasLink()) || new URLSearchParams(location.hash.slice(1)).has("room"))) startStoreLoader();
else if (!storeBuild && directory) resume(directory);
else startScreen();
takeOpenedLink();
