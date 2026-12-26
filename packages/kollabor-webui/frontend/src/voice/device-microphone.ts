// The microphone that this device talks with (#3638). The pick stays in this browser, so a phone and a computer never
// share one. No React in here.

export type DeviceMicrophone = { id: string; label: string };

const KEY = "kollab:voice-microphone";
const listeners = new Set<() => void>();

function saved(): DeviceMicrophone | null {
  try {
    const pick = JSON.parse(window.localStorage.getItem(KEY) ?? "null") as Partial<DeviceMicrophone> | null;
    return typeof pick?.id === "string" && typeof pick.label === "string" ? { id: pick.id, label: pick.label } : null;
  } catch {
    return null; // no storage here
  }
}

let picked = saved();

/** The picked microphone. Null: the one that the device itself uses. */
export const pickedMicrophone = () => picked;

export function pickMicrophone(microphone: DeviceMicrophone | null) {
  picked = microphone;
  try {
    if (microphone) window.localStorage.setItem(KEY, JSON.stringify(microphone));
    else window.localStorage.removeItem(KEY);
  } catch {
    // No storage here: the pick holds until the page closes.
  }
  listeners.forEach((listener) => listener());
}

export function onMicrophonePick(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** What to ask the browser for. While the picked microphone is not connected, the device gives its own. */
export const microphoneWish = (): MediaTrackConstraints => ({
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
  ...(picked ? { deviceId: { ideal: picked.id } } : null),
});

/** Chrome puts the device's own choice first a second time, under one of these. */
const ALIASES = new Set(["default", "communications"]);
/** "MacBook Pro Microphone (Built-in)", "Studio Mic (046d:0825)" */
const short = (label: string) => label.replace(/ \((Built-in|Bluetooth|Virtual|[0-9a-f]{4}:[0-9a-f]{4})\)$/i, "");

/** This device's microphones, and which one it uses itself. Null until the person has allowed the microphone once:
 * before that, a browser does not say their names. */
export async function listMicrophones(): Promise<{ own: string; all: DeviceMicrophone[] } | null> {
  const found = (await navigator.mediaDevices.enumerateDevices()).filter((it) => it.kind === "audioinput" && it.label);
  if (!found.length) return null;
  const real = found.filter((it) => !ALIASES.has(it.deviceId));
  const own = real.find((it) => it.groupId === found[0].groupId) ?? found[0]; // the device's own choice comes first
  const all = real.map((it) => ({ id: it.deviceId, label: short(it.label) }));
  if (picked && !all.some(({ id }) => id === picked!.id)) {
    const again = all.find(({ label }) => label === picked!.label); // a browser may give it another number
    if (again) pickMicrophone(again);
  }
  return { own: short(own.label), all };
}

/** The picked microphone is not connected: its name, and the name of the one that Kollab hears with now. */
export async function missingMicrophone(): Promise<{ wanted: string; used: string } | null> {
  const list = picked && (await listMicrophones());
  return list && picked && !list.all.some(({ id }) => id === picked!.id) ? { wanted: picked.label, used: list.own } : null;
}
