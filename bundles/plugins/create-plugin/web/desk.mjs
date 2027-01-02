// The documents of a page: which one is open, what was typed but not saved, and what belongs to it. The engine half is
// `Library` in python/panel_engine.py.

export const documentKey = item => `${item.file}#${item.heading ?? ""}#${item.nth ?? 0}`;
const plain = ({ file, heading = null, nth = 0 }) => ({ file, heading, nth });
const NOTHING = { panels: {}, notes: {} };
const PAUSE_MS = 700; // typing without a pause this long is one step for Undo

export class Desk {
  /** `store` is the PanelStore whose state this fills in. Unsaved text survives a reload in `storage`. */
  constructor(store, name, storage) {
    Object.assign(this, { store, prefix: `kollab-panels:${name}:`, storage, drafts: new Map(), notes: new Map() });
    try {
      for (const key of Object.keys(storage ?? {})) if (key.startsWith(this.prefix)) this.drafts.set(key.slice(this.prefix.length), JSON.parse(storage[key]));
    } catch { /* a broken or blocked storage only means that nothing is remembered */ }
  }

  get doc() { return this.store.getState().doc; }
  set(changes) { this.store.set({ doc: { ...this.doc, ...changes } }); }
  unsaved = key => this.drafts.has(key);

  /** The folder the documents are in: that of the chat the page was opened from, until there is a list of documents to keep. */
  async look(chat) {
    let library = await this.store.api.get(`library${chat ? `?chat=${encodeURIComponent(chat)}` : ""}`);
    const listed = this.store.getState().design?.pages.some(page => page.panels.some(panel => panel.blocks[0]?.type === "documents"));
    if (library.chatFolder && (!library.folder || !listed)) library = await this.store.api.put("library", { chat });
    const { about } = await this.store.api.post("document/open", { document: null });
    this.store.set({ library, general: this.withNotes(null, about) });
  }

  async useChat(chat) {
    this.store.set({ library: await this.store.api.put("library", { chat }) });
  }

  async open(item) {
    const key = documentKey(item);
    if (this.doc?.key === key && !this.doc.error) return;
    this.store.set({ doc: { key, item, text: "", saved: "", sha: "", past: [], future: [], about: NOTHING, busy: "opening", error: null } });
    try {
      const { text, sha, about } = await this.store.api.post("document/open", { document: plain(item) });
      if (this.doc.key !== key) return;
      const draft = this.drafts.get(key);
      // A draft keeps the version it was typed over, so saving it still notices a change from elsewhere.
      this.set({ text: draft?.text ?? text, saved: draft?.saved ?? text, sha: draft?.sha ?? sha, about: this.withNotes(key, about), busy: null });
    } catch (error) { if (this.doc.key === key) this.set({ busy: null, error: error.message }); }
  }

  async reload() {
    const { doc } = this;
    if (!doc || doc.error) return;
    const { about } = await this.store.api.post("document/open", { document: plain(doc.item) });
    if (this.doc?.key === doc.key) this.set({ about: this.withNotes(doc.key, about) });
  }

  keepDraft() {
    const { key, text, saved, sha } = this.doc;
    if (text === saved) this.drafts.delete(key); else this.drafts.set(key, { text, saved, sha });
    try {
      if (text === saved) this.storage?.removeItem(this.prefix + key); else this.storage?.setItem(this.prefix + key, JSON.stringify({ text, saved, sha }));
    } catch { /* full: the text is still here until the app closes */ }
  }

  type(text, now = Date.now()) {
    const { doc } = this;
    const pause = now - (doc.typedAt ?? 0) > PAUSE_MS;
    this.set({ text, typedAt: now, future: [], past: pause ? [...doc.past.slice(-199), doc.text] : doc.past });
    this.keepDraft();
  }

  step(from, to) {
    const { doc } = this, steps = doc[from];
    if (!steps.length) return;
    this.set({ text: steps.at(-1), [from]: steps.slice(0, -1), [to]: [...doc[to], doc.text], typedAt: 0 });
    this.keepDraft();
  }
  undo = () => this.step("past", "future");
  redo = () => this.step("future", "past");

  /** `over` writes the text over a change from elsewhere. The engine keeps every version it replaces. */
  async save(over = false) {
    const { doc } = this;
    if (doc.busy || doc.text === doc.saved) return;
    this.set({ busy: "saving", problem: null, conflict: false });
    try {
      const sha = over ? (await this.store.api.post("document/open", { document: plain(doc.item) })).sha : doc.sha;
      const saved = await this.store.api.put("document", { document: plain(doc.item), text: doc.text, sha });
      const item = { ...saved.document, title: doc.item.title === doc.item.heading ? saved.document.heading : doc.item.title }, key = documentKey(item);
      this.drafts.delete(doc.key);
      try { this.storage?.removeItem(this.prefix + doc.key); } catch { /* blocked storage kept nothing */ }
      if (key !== doc.key) this.rename(doc.key, item);
      if (this.doc.key !== doc.key) return;
      // What was typed while it was saving stays, on top of what is saved now.
      const typed = this.doc.text === doc.text ? saved.text : this.doc.text;
      this.set({ item, key, text: typed, saved: saved.text, sha: saved.sha, busy: null });
      this.keepDraft();
    } catch (error) {
      if (this.doc.key === doc.key) this.set({ busy: null, problem: error.message, conflict: error.status === 409 });
    }
  }

  /** The heading of a document changed, so the list has to follow. */
  rename(key, item) {
    this.store.edit(design => {
      for (const page of design.pages) for (const panel of page.panels) for (const block of panel.blocks) {
        if (block.type === "documents") block.items = block.items.map(entry => documentKey(entry) === key ? { title: item.title, ...plain(item) } : entry);
      }
    }, { undo: false });
  }

  /** Throws the typed text away and shows what is in the file. */
  async takeFile() {
    const { doc } = this;
    this.set({ text: doc.saved });
    this.keepDraft();
    this.store.set({ doc: null });
    await this.open(doc.item);
  }

  note(panel, text, document) {
    const change = about => ({ ...about, notes: { ...about.notes, [panel]: text } });
    if (document) this.set({ about: change(this.doc.about) }); else this.store.set({ general: change(this.store.getState().general ?? NOTHING) });
    const of = document ? documentKey(document) : null, key = `${of ?? ""}|${panel}`;
    clearTimeout(this.notes.get(key)?.timer);
    this.notes.set(key, { of, document: document ? plain(document) : null, panel, text, timer: setTimeout(() => this.saveNote(key), this.store.saveMs) });
  }

  async saveNote(key) {
    const note = this.notes.get(key);
    clearTimeout(note.timer);
    try {
      await this.store.api.put("document/notes", { document: note.document, panel: note.panel, text: note.text });
      if (this.notes.get(key) === note) this.notes.delete(key); // otherwise more was typed meanwhile
      if (this.store.getState().problem) this.store.set({ problem: null });
    } catch (error) { this.store.set({ problem: `Notes not saved: ${error.message}` }); }
  }

  /** Before a task goes to the agent: it reads the saved notes. */
  saveNotes() { return Promise.all([...this.notes.keys()].map(key => this.saveNote(key))); }

  /** What the engine has about a document (null: about none), with the notes that are not saved yet. */
  withNotes(of, about) {
    const typed = [...this.notes.values()].filter(note => note.of === of).map(note => [note.panel, note.text]);
    return typed.length ? { ...about, notes: { ...about.notes, ...Object.fromEntries(typed) } } : about;
  }

  tick(panel, block, item) {
    const { doc } = this, written = doc.about.panels[panel];
    const blocks = written.blocks.map((entry, at) => at !== block ? entry : { ...entry, items: entry.items.map((row, index) => index === item ? { ...row, done: !row.done } : row) });
    this.set({ about: { ...doc.about, panels: { ...doc.about.panels, [panel]: { ...written, blocks } } } });
    this.store.api.put("document/panel", { document: plain(doc.item), panel, blocks }).catch(error => this.store.set({ problem: `Not saved: ${error.message}` }));
  }
}
