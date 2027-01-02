# Create Plugin — Kollab Plugin Studio

A built-in plugin that makes plugins. Pick a template and an agent fills its panels; arrange the page by hand; make it.

## One page, one engine
Create Plugin and every plugin it makes run the same two halves:
- `python/panel_engine.py`: the saved design, the documents, and the plugin's one agent. It ships inside every made plugin as its engine.
- `web/`: `renderer.mjs` draws a page from the design with json-render, `live.mjs` has the panels that do something (document list,
  editor, notes), `store.mjs` holds the design and talks to the agent, `desk.mjs` holds the open document, `kit.mjs` has what both
  pages share, `editor.mjs` is the layout editor, `creator.mjs` is the maker and `made.mjs` a made plugin. One bundle holds all of it.

`python/creator_engine.py` adds the list of made plugins and `POST /made`, which copies Kollab's own files plus the design.
Nothing the agent or the person wrote becomes code.

## How the page works
- **The page is the editor.** What is on the screen is what the plugin will look like. The toolbar has one Panel icon: it is dragged to
  where the panel goes, and panels are dragged around by their title. A click on the icon, and Up, Down, Left, Center and Right in a
  panel's settings, do the same without a drag.
- **There is one kind of panel.** The person says in it what it should do, and that is its prompt. The agent decides whether that is a list
  of documents, an editor, a place for notes, or something it writes. It also names the panel.
- **Refresh**, next to a panel's title, gives the agent the panel's prompt and what the panel holds now. The icon turns into a spinner until
  the new content is there.
- **Documents.** The list comes from the text files (`.md`, `.markdown`, `.txt`) in the folder of the chat the page was opened from. A document is
  a file, or one heading in it with its text. Panels about the open document (`each` in the design) keep one result for each document in
  `documents.json`, and so do notes. A made plugin starts with a copy of them. Their request holds the open document in full, the others shortened, and all notes as settled.
- **Saving** happens only when the person presses Save. It replaces that document in its file and nothing else, refuses when it changed on
  disk since it was opened, and keeps the last 50 versions of the file in the plugin's data folder (`versions/`). Unsaved text stays in
  the browser. Only the person at this computer can open and save: `_local_person` guards every document route.
- **Columns.** `columnsOf` in `web/renderer.mjs` decides which panels each column shows; `PLACES` in `python/panel_engine.py` tells the
  agent the same thing. Change both together. A made plugin leaves out empty columns.
- **The agent** starts when a template is picked or a panel is filled, never by itself. Later requests and choices go to the same agent
  for as long as it is there (five minutes after its last answer, up to 4 hours or 250,000 tokens). Each request about a document gets an agent
  of its own. It has no tools and a short prompt of its own. A question shows in the panel it is about, and the other panels stay usable.
- **Model**, next to the templates, starts on "Same as This Chat": the agent runs on the login, model and effort of the open chat, and
  only then gets the end of that chat. It always gets the names and headings of the text files. A chat on an ACP harness or on another computer cannot be copied,
  so the picker says why and shows the default.
- **Limits:** 12 pages, 50 panels on a page. Hidden panels count.
- **Look:** `web/style.css` uses Kollab's color, radius and type tokens only. The page around it scrolls.
- **No files are written into the plugin's folder while it runs.** Kollab turns a plugin off when its files are not the approved ones.
- **Add to Kollab** sends the window event `kollab:add-made-plugin` with the id and the receipt's `filesSha256`. `App.tsx` answers with Kollab's
  own review window (`POST /plugins/made/{id}/install`), and opens the plugin once the person has confirmed it.
- **Editing a made plugin** happens in the plugin itself: Edit Layout opens `editor.mjs`, the same editor Create Plugin uses. Changes are saved in the
  plugin's own data, so its files stay the approved ones and nothing is installed again. `GET /made` lists what was made here; no screen uses it yet.
- **Talking instead of typing.** `k.Dictate` is Kollab's microphone button. It stands under a panel's prompt, a question's answer and notes, and gives the
  plugin only the words. The computer that hears for voice writes them down, and no sound is kept.

## Build and activation
Existing root frontend and wheel/sdist staging mechanisms build stable ID create-plugin without a dependency on ManuCraft. Root frontend versions are pinned through its lockfile.

This candidate starts disabled. Local Settings > Plugins > Create Plugin shows that it uses agents and text files, and an exact bundled revision review. Approve and Enable activates that revision; Cancel leaves it disabled. Revision changes invalidate approval. Disable revokes the grant only after any retained native process has exited. The stable bundled entry ships with Kollab rather than a dev attachment. 

Standalone tests: python3 -m pytest -q python; in web, npm ci, npm test, npm run build. They use a scripted agent, not a real one. Production build uses root frontend tools and shared Zod.
