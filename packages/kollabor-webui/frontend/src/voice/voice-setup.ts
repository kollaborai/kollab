// The computer's one voice setup as the page shows it (#2976): the ring, its card, the page in Settings. No React in here.
// With another computer that hears and speaks it is about both, and "away" while that one is off (#904).
import type { EngineApi } from "../api";

type Bytes = { downloaded: number; total: number };
/** A download of the engine's: the whole setup, or one more model (#3638). */
export type Download = Bytes & {
  state: "needed" | "running" | "paused" | "ready" | "error" | "unsupported";
  problem: { kind: "internet" | "space" | "memory" | "other"; detail: string; needed?: number; free?: number } | null;
};
/** A server that hears and speaks in place of a computer (#3685). The engine gives its keys to no page. */
export type VoiceServer = {
  way: "api" | "websocket" | "livekit";
  address: string;
  /** Only "websocket" has two. */
  speak_address: string;
  hearing_model: string;
  speaking_model: string;
  voice: string;
  host: string;
  /** It is a company's, for everybody who pays. */
  company: boolean;
  has_key: boolean;
  has_secret: boolean;
};
/** Why another computer that hears and speaks does not answer: it is off, lets nobody in from here, or is too old. */
export type Away = "off" | "closed" | "old";
export type VoiceSetupStatus = Omit<Download, "state" | "problem"> & {
  state: Download["state"] | "away";
  problem: Download["problem"] | { kind: Away; detail: string };
  seconds_left: number | null;
  parts: Partial<Record<"support" | "hearing" | "speaking", Bytes>>;
  /** The name of the computer that voice runs on, and whether that is the one behind this page. */
  computer: string;
  here: boolean;
  /** Voice runs on this server. Then `computer` is its name. */
  server?: VoiceServer;
  /** The picked voice. Null when the picked speech engine has no samples. */
  voice: string | null;
};

export type VoiceSetupView = {
  /** Null until the engine has answered, and with an engine that has no voice setup. */
  status: VoiceSetupStatus | null;
  /** Settings > Voice shows the setup, also when it is done meanwhile. */
  page: boolean;
  /** The card at the ring is open. */
  card: boolean;
  /** Voice got ready while this page was open, and nobody has pressed it away yet. */
  fresh: boolean;
  /** A chat is open that a talk can start in. */
  canTalk: boolean;
  /** Settings lie over the ring: its card waits behind them. */
  covered: boolean;
  /** Settings > Voice shows Runs On, the list of the person's computers. */
  runsOn: boolean;
};

export const NO_SETUP: VoiceSetupView = {
  status: null, page: false, card: false, fresh: false, canTalk: false, covered: false, runsOn: false,
};

export const POLL_MS = 1000;
export const AWAY_MS = 5000;
export const CARD_MS = 4000;

type Screen = { open: () => void; close: () => void };

export class VoiceSetup {
  private view = NO_SETUP;
  private listeners = new Set<() => void>();
  private poll: ReturnType<typeof setTimeout> | undefined;
  private fold: ReturnType<typeof setTimeout> | undefined;
  private brief = false; // the card came by itself and goes by itself
  private talk: (() => void) | null = null;
  private asked = 0;

  constructor(private api: Pick<EngineApi, "json">, private screen: Screen) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };
  getView = () => this.view;

  private set(change: Partial<VoiceSetupView>) {
    this.view = { ...this.view, ...change };
    this.listeners.forEach((listener) => listener());
  }

  /** Watch the engine's setup from now on. Returns what ends it. */
  watch(): () => void {
    const look = () => { if (!document.hidden) void this.refresh(); };
    look();
    document.addEventListener("visibilitychange", look);
    window.addEventListener("focus", look);
    return () => {
      document.removeEventListener("visibilitychange", look);
      window.removeEventListener("focus", look);
      clearTimeout(this.poll);
      clearTimeout(this.fold);
      this.asked += 1;
    };
  }

  refresh = () => this.ask("", "GET");
  start = () => this.ask("/start");
  pause = () => this.ask("/pause");
  pick = (voice: string) => {
    const { status } = this.view;
    if (status) this.set({ status: { ...status, voice } });
    return this.ask("/voice", "POST", JSON.stringify({ voice }));
  };

  private async ask(path: string, method = "POST", body?: string) {
    const mine = ++this.asked;
    clearTimeout(this.poll);
    const said = await this.api.json<VoiceSetupStatus>(`/voice/setup${path}`, { method, body }).catch(() => null);
    if (mine !== this.asked) return;
    // No setup in the answer: the engine is away for a moment, or is older than this page.
    const before = this.view.status;
    const status = said?.parts ? said : before;
    // Not for a computer that was ready all along, and was off or not picked (#904).
    const done = status?.state === "ready" && before?.computer === status.computer
      && setupPending(before) && before.state !== "needed";
    this.set({ status, ...(done ? { fresh: true, card: !this.view.page } : null) });
    if (done) this.stay(); // this card waits for the person
    const wait = moves(status) ? POLL_MS : status?.state === "away" ? AWAY_MS : 0;
    if (wait && !document.hidden) this.poll = setTimeout(() => void this.refresh(), wait);
  }

  /** The microphone was pressed and voice is not here yet: show the setup, and begin it. */
  open = () => {
    this.set({ page: true, card: false });
    this.screen.open();
    if (this.view.status?.state === "needed" || this.view.status?.state === "error") void this.start();
  };

  /** Settings > Voice > Runs On, also from a chat. */
  chooseComputer = () => {
    this.set({ page: false, card: false, runsOn: true });
    this.screen.open();
  };
  leaveComputers = () => { if (this.view.runsOn) this.set({ runsOn: false }); };

  /** Settings show the setup page. They go on with it until they close, also when voice is ready meanwhile. */
  shown = () => { if (!this.view.page) this.set({ page: true, card: false }); };

  /** Settings opened or closed. While the setup they showed goes on, the card says for a moment where to find it. */
  settings = (open: boolean) => {
    const { covered, page, status } = this.view;
    if (covered === open) return;
    if (!open) this.leaveComputers();
    if (open || !page) return this.set({ covered: open });
    const card = moves(status);
    this.set({ covered: false, page: false, card, fresh: false });
    this.brief = card;
    this.hold(false);
  };

  /** A card that came by itself waits while the pointer or the keyboard is on it, and comes back if they reach it as it fades. */
  hold = (on: boolean) => {
    clearTimeout(this.fold);
    if (!this.brief) return;
    if (!on) this.fold = setTimeout(() => this.set({ card: false }), CARD_MS);
    else if (!this.view.card) this.set({ card: true });
  };

  private stay() {
    this.brief = false;
    clearTimeout(this.fold);
  }

  /** The person opens or closes the card: it stays as they leave it. */
  setCard = (card: boolean) => {
    this.stay();
    if (card !== this.view.card) this.set({ card, ...(card ? null : { fresh: false }) });
  };

  /** A chat is open: Start Talking starts a talk in it. */
  chat(talk: () => void): () => void {
    this.talk = talk;
    this.set({ canTalk: true });
    return () => {
      if (this.talk !== talk) return;
      this.talk = null;
      this.set({ canTalk: false });
    };
  }

  startTalking = () => {
    this.set({ page: false, card: false, fresh: false });
    this.screen.close();
    this.talk?.();
  };
}

/** It is at work, or tries again by itself soon. */
export const moves = (status: Download | VoiceSetupStatus | null) => status?.state === "running" || status?.problem?.kind === "internet";

export const setupPending = (status: VoiceSetupStatus | null) =>
  !!status && !["ready", "unsupported", "away"].includes(status.state);
/** The other computer, or the server, that hears and speaks. Null while this computer does. */
export const elsewhere = (status: VoiceSetupStatus | null) => (status?.here === false ? status.computer : null);
/** Where the person's voice goes, in words. Null: it stays on the computer of this page. */
export function goesTo({ computer, here, server }: Pick<VoiceSetupStatus, "computer" | "here" | "server">, phone: boolean): string | null {
  if (server) return `${computer}, ${server.company ? "a company's service" : "your own server"}`;
  return here === false || phone ? `${computer}, your own computer, and stays there` : null;
}

export const shareOf = ({ downloaded, total }: Bytes) => (total ? Math.min(1, downloaded / total) : 0);
/** How full the ring is. The first packages count when they are here, so until then it spins. */
export const ringShare = (status: VoiceSetupStatus) => (status.state === "running" && !status.downloaded ? null : shareOf(status));

const gb = (bytes: number) => (bytes / 1e9).toFixed(1);
const mb = (bytes: number) => Math.round(bytes / 1e6);
export const size = (bytes: number) => (bytes >= 1e9 ? `${gb(bytes)} GB` : `${mb(bytes)} MB`);
/** "1.2 of 2.5 GB". A small one counts in MB: "0.1 of 0.1 GB" would say nothing. */
export const amount = ({ downloaded, total }: Bytes) =>
  total >= 2e8 ? `${gb(downloaded)} of ${gb(total)} GB` : `${mb(downloaded)} of ${mb(total)} MB`;
/** "5 GB", and "0.1 GB" when only a small part is missing. */
export const roughly = (bytes: number) => `${bytes >= 1e9 ? Math.round(bytes / 1e9) : gb(bytes)} GB`;

export function timeLeft(status: VoiceSetupStatus): string {
  if (status.state !== "running") return "";
  if (status.downloaded >= status.total) return "Almost ready";
  if (!status.downloaded) return "Starting";
  return status.seconds_left === null ? "" : `About ${Math.max(1, Math.ceil(status.seconds_left / 60))} min left`;
}

/** What stopped it, in one title, one line and one button. */
export function trouble(status: Download | VoiceSetupStatus): { title: string; line: string; button: string } | null {
  const kept = `${amount(status)} is kept`;
  if (status.state === "paused") return { title: "Setup Paused", line: kept, button: "Resume" };
  if (status.state !== "error") return null;
  const { kind, detail, needed = 0, free = 0 } = (status.problem ?? { kind: "other", detail: "" }) as NonNullable<Download["problem"]>;
  if (kind === "internet") return { title: "Internet Dropped", line: kept, button: "Try Again" };
  if (kind === "space") {
    return { title: "Not Enough Space", line: `${Math.ceil(needed / 1e9)} GB needed, ${Math.floor(free / 1e9)} GB free`, button: "Check Again" };
  }
  if (kind === "memory") return { title: "Not Enough Memory", line: "Close some apps, then try again.", button: "Try Again" };
  return { title: "Setup Stopped", line: detail, button: "Try Again" };
}
