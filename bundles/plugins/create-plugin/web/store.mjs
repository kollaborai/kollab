import { Desk, documentKey } from "./desk.mjs";

// One design and one agent. Create Plugin and every plugin it makes run on this store; the engine half is
// python/panel_engine.py. It lives as long as the app is open, so leaving the page loses nothing.

const clone = value => JSON.parse(JSON.stringify(value));
const BUSY = ["working", "stopping"];
const NO_AGENT = { turn: null, state: "idle", message: "", session: null, fill: [], document: null, panels: {}, questions: {} };
export const NEW_PANEL = "New Panel"; // as in python/panel_engine.py: the agent names a panel that is still called this

export const allPanels = design => design.pages.flatMap(page => page.panels);
export const kindOf = panel => ["documents", "editor", "notes"].find(kind => panel.blocks[0]?.type === kind) ?? null;
export const findPanel = (design, id) => allPanels(design).find(panel => panel.id === id);
const listed = names => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

export class PanelStore {
  /** `tellMs`: how long choices settle before the agent hears about them; null keeps them for its next request. */
  constructor({ api, name = "", first = null, pollMs = 1000, saveMs = 400, tellMs = null, storage = null, Dictate = null }) {
    Object.assign(this, { api, first, pollMs, saveMs, tellMs, Dictate, listeners: new Set(), waiting: [], untold: false, sending: false, revision: null });
    this.state = { design: null, past: [], future: [], agent: NO_AGENT, waiting: [], models: null, loadout: null, chat: null, agents: false, problem: null, editing: null, library: null, general: null, doc: null };
    this.desk = new Desk(this, name, storage);
  }

  getState = () => this.state;
  subscribe = listener => { this.listeners.add(listener); return () => this.listeners.delete(listener); };
  set(changes) {
    this.state = { ...this.state, ...changes };
    for (const listener of this.listeners) listener();
  }

  /** Reads the saved design and what the agent is doing. Only the first call does anything. */
  open() {
    this.opened ??= this.load().catch(error => { this.opened = null; this.set({ problem: error.message || "Kollab did not answer. Open this page again." }); });
    return this.opened;
  }

  async load() {
    const { design, revision, agents } = await this.api.get("design");
    this.revision = revision;
    this.saved = design;
    this.set({ design: design ?? this.first(), agents, problem: null });
    if (agents) await this.look();
  }

  async listModels(chat) {
    this.set({ chat, models: null });
    this.desk.look(chat).catch(error => this.set({ problem: `Your files could not be read: ${error.message}` }));
    if (!this.state.agents) return;
    // Without the list a request still works: the engine looks the chat's model up itself.
    const models = await this.api.get(`loadouts${chat ? `?chat=${encodeURIComponent(chat)}` : ""}`).catch(() => null);
    if (this.state.chat === chat) this.set({ models });
  }

  // The design --------------------------------------------------------------------------------------------------------

  /** `change` edits a copy and returns false to leave everything as it was. */
  edit(change, { undo = true, tell = false } = {}) {
    const { design, past } = this.state;
    const next = clone(design);
    if (!design || change(next) === false) return false;
    this.set({ design: next, ...(undo ? { past: [...past.slice(-29), design], future: [] } : {}) });
    this.save();
    if (tell) { this.untold = true; this.settle(); }
    return true;
  }

  step(from, to) {
    const { design } = this.state, steps = this.state[from];
    if (!steps.length) return;
    const back = from === "past" ? steps.at(-1) : steps[0];
    const rest = from === "past" ? steps.slice(0, -1) : steps.slice(1);
    // The turn that was put in stays put in: undoing it must not let it come back by itself.
    this.set({ design: { ...back, applied: design.applied }, [from]: rest, [to]: to === "past" ? [...this.state.past, design] : [design, ...this.state.future] });
    this.save();
  }
  tick = (panelId, block, item) => this.edit(next => {
    const entry = findPanel(next, panelId).blocks[block].items[item];
    entry.done = !entry.done;
  });
  undo = () => this.step("past", "future");
  redo = () => this.step("future", "past");

  save() {
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.saveNow(), this.saveMs);
  }

  async saveNow() {
    clearTimeout(this.saveTimer);
    if (this.saving) { await this.saving; return this.saveNow(); }
    const design = this.state.design;
    if (design === this.saved) return;
    this.saving = this.api.put("design", { design, revision: this.revision }).then(({ revision }) => {
      this.revision = revision; this.saved = design;
      if (this.state.problem) this.set({ problem: null });
    }, async error => {
      if (error.status !== 409) return this.set({ problem: `Not saved: ${error.message}` });
      const current = await this.api.get("design");
      this.revision = current.revision; this.saved = current.design;
      this.set({ design: current.design, past: [], future: [], problem: "This changed in another window. You see that version now." });
    }).catch(error => this.set({ problem: `Not saved: ${error.message}` })).finally(() => { this.saving = null; });
    await this.saving;
  }

  // The agent ---------------------------------------------------------------------------------------------------------

  /** "waiting", "working", "question", "failed", or null for one panel. */
  panelState(id) {
    const { agent, waiting, doc } = this.state;
    // Work on another document's panel does not show on this one's.
    const here = document => !document || documentKey(document) === doc?.key;
    if (waiting.some(item => item.id === id && here(item.document))) return "waiting";
    if (agent.questions[id] && here(agent.questions[id].document)) return "question";
    if (!agent.fill.includes(id) || !here(agent.document)) return null;
    return agent.state === "working" ? "working" : agent.state === "failed" ? "failed" : null;
  }

  /** One line on what the agent is doing, or "" when it did nothing yet. */
  status() {
    const { agent, design, waiting } = this.state;
    const names = ids => listed(ids.map(id => findPanel(design, id)?.title).filter(Boolean));
    if (agent.state === "stopping") return "Stopping the agent.";
    if (agent.state === "working") {
      const filling = names(agent.fill);
      return `${filling ? `The agent is filling ${filling}.` : "The agent is looking at your changes."}${waiting.length ? ` Next: ${names(waiting.map(item => item.id))}.` : ""}`;
    }
    if (agent.state === "failed") return agent.message;
    const asked = names(Object.keys(agent.questions));
    if (asked) return `The agent has a question about ${asked}.`;
    return { stopped: "The agent was stopped.", done: agent.document ? "The agent is done." : "The agent is done. Undo brings the last version back." }[agent.state] ?? "";
  }

  /** Gives the agent the task to fill these panels, about the document that is open now. */
  ask(ids) {
    const { design, doc } = this.state;
    const document = doc && !doc.error ? { file: doc.item.file, heading: doc.item.heading ?? null, nth: doc.item.nth ?? 0 } : null;
    const same = (left, right) => left.id === right.id && JSON.stringify(left.document) === JSON.stringify(right.document);
    const wanted = ids.map(id => findPanel(design, id)).filter(panel => panel && !panel.hidden)
      // Only a panel that is about the document, or may turn out to be, needs its text.
      .map(panel => ({ id: panel.id, document: panel.each || (!panel.blocks.length && doc) ? document : null }));
    this.queue([...this.waiting, ...wanted.filter(item => !this.waiting.some(other => same(item, other)))]);
    this.next();
  }

  answer(panel, text) {
    this.reply = { panel, text, document: this.state.agent.questions[panel]?.document ?? null };
    this.next();
  }

  queue(waiting) { this.waiting = waiting; this.set({ waiting }); }

  settle() {
    clearTimeout(this.tellTimer);
    if (this.tellMs !== null) this.tellTimer = setTimeout(() => this.next(true), this.tellMs);
  }

  /** Sends what is due once the agent is free: an answer, then panels, then choices it did not hear about. */
  next(settled = false) {
    const { agent } = this.state;
    if (this.sending || agent.state === "working") return;
    if (this.reply) {
      const { document, ...reply } = this.reply;
      this.reply = null;
      return this.send([reply.panel], document, reply);
    }
    if (this.waiting.length) {
      const { document } = this.waiting[0], now = this.waiting.filter(item => JSON.stringify(item.document) === JSON.stringify(document));
      this.queue(this.waiting.filter(item => !now.includes(item)));
      const fill = now.map(item => item.id).filter(id => findPanel(this.state.design, id));
      return fill.length ? this.send(fill, document) : this.next();
    }
    // Choices alone never start an agent: only one that is there and well hears about them.
    if (this.untold && settled && agent.state === "done") return this.send([]);
  }

  async send(fill, document = null, answer = null) {
    const { design, loadout, models, chat } = this.state;
    const usesChat = loadout === null && chat && !(models?.chat?.problem) && (!models || models.chat);
    this.sending = true;
    this.untold = false;
    const before = this.state.agent;
    const turn = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12).padEnd(10, "0")}`;
    this.set({ agent: { ...before, turn, state: "working", message: "", fill, document, panels: {}, questions: Object.fromEntries(Object.entries(before.questions).filter(([id]) => !fill.includes(id))) } });
    try {
      await this.desk.saveNotes();
      this.set({ agent: await this.api.post("builder", { turn, design, fill, loadout, chat: usesChat ? chat : null, answer, document }) });
    } catch (error) {
      this.queue([]);
      this.set({ agent: { ...before, turn, state: "failed", message: error.message || "The agent could not be started. Ask again.", fill, document, panels: {} } });
    } finally { this.sending = false; }
    this.watch();
  }

  watch() {
    clearTimeout(this.lookTimer);
    if (BUSY.includes(this.state.agent.state)) this.lookTimer = setTimeout(() => this.look(), this.pollMs);
  }

  async look() {
    try {
      const agent = await this.api.get("builder");
      if (this.sending) return; // a newer request went out while this answer was on its way
      // What it wrote about a document is with that document: get it first, so that the panel goes from working to filled.
      if (agent.state === "done" && agent.document) await this.desk.reload().catch(error => this.set({ problem: error.message }));
      if (this.sending) return;
      this.set({ agent });
      this.takeIn(agent);
      if (agent.state === "failed" || agent.state === "stopped") this.queue([]);
      else { this.next(); if (this.untold) this.settle(); }
    } catch { /* the engine is restarting: keep asking */ }
    this.watch();
  }

  /** Puts what the agent wrote into its panels, once. */
  takeIn(agent) {
    const { design } = this.state;
    if (agent.state !== "done" || !agent.turn || design.applied === agent.turn) return;
    let changed = false;
    const next = clone(design);
    for (const [id, { blocks, each, title }] of Object.entries(agent.panels)) {
      const panel = findPanel(next, id);
      if (!panel) continue;
      const before = JSON.stringify(panel);
      // What is about a document is kept with the document, not in the design.
      Object.assign(panel, { each, blocks: each ? [] : blocks, title: title && panel.title === NEW_PANEL ? title : panel.title });
      changed ||= JSON.stringify(panel) !== before;
    }
    this.edit(copy => { Object.assign(copy, next, { applied: agent.turn }); }, { undo: changed });
  }

  async stop() {
    this.queue([]);
    this.reply = null;
    try { this.set({ agent: await this.api.delete("builder") }); }
    catch (error) { this.set({ problem: error.message }); }
    this.watch();
  }
}
