"""The plugin's engine as the page uses it: one agent for the whole design, a design that survives, plugins made from it."""
import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import creator_engine
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine import server
from kollabor_engine.routes import loadouts as host_loadouts
from kollabor_engine.routes import plugins as host_plugins
from kollabor_engine.routes import profiles as host_profiles

from kollabor_plugins.agent_runs import Refused

panel_engine = creator_engine.panel_engine
ROOT = Path(__file__).resolve().parents[1]


class Agents:
    """The host's side: what it was asked, and the answers the test hands back."""

    def __init__(self):
        self.runs, self.sent, self.closed, self.refuse_run, self.refuse_resume = {}, [], [], None, None

    def _start(self, kind, session, **request):
        run_id = f"run-{len(self.sent) + 1}"
        self.sent.append({"kind": kind, **request})
        self.runs[run_id] = {"status": "running", "final_text": "", "session_id": session, "resumable": False, "error": ""}
        return {"run_id": run_id, "session_id": session}

    async def run(self, **request):
        if self.refuse_run:
            raise self.refuse_run
        return self._start("run", f"plugin-{len(self.sent) + 1}", **request)

    async def resume(self, *, previous_run_id, answer_text, idempotency_key):
        if self.refuse_resume or not self.runs[previous_run_id]["resumable"]:
            raise self.refuse_resume or Refused("Previous turn is not available for an answer", 409)
        self.runs[previous_run_id]["resumable"] = False
        return self._start("resume", self.runs[previous_run_id]["session_id"], brief=answer_text, key=idempotency_key)

    def get(self, run_id):
        return self.runs[run_id]

    def close(self, run_id):
        self.closed.append(run_id)

    def cancel(self, run_id):
        self.runs[run_id].update(status="cancelled", cancellation_confirmed=False)

    def reply(self, value, **changes):
        text = value if isinstance(value, str) else json.dumps(value)
        self.runs[f"run-{len(self.sent)}"].update(status="done", final_text=text, resumable=True, **changes)


@pytest.fixture(autouse=True)
def host(monkeypatch):
    providers = {"openai": "openai", "harness": "acp"}
    rows = [SimpleNamespace(name="Everyday", provider_profile="openai", model="model-a", implicit=False),
            SimpleNamespace(name="Harness", provider_profile="harness", model="model-b", implicit=False)]
    profiles = SimpleNamespace(get_profile=lambda name: SimpleNamespace(get_provider=lambda: providers[name]))
    monkeypatch.setattr(host_loadouts, "_services", lambda: (None, profiles, SimpleNamespace(list_loadouts=lambda: rows)))
    monkeypatch.setattr(host_profiles, "_default_loadout", lambda _pm: {"name": "Everyday", "model": "model-a", "provider": "openai"})
    monkeypatch.setattr(server, "get_session_registry", lambda: {})
    monkeypatch.setattr(host_plugins, "_full_local_user", lambda scope: (b"x-far-away", b"1") not in scope["headers"])


@pytest.fixture
def context(tmp_path):
    root = tmp_path / "bundle"
    (root / "web/dist").mkdir(parents=True)
    (root / "web/dist/index.js").write_text("export default () => {}")
    (root / "web/dist/index.css").write_text("")
    for name in ("python", "licenses", "THIRD-PARTY-NOTICES.md"):
        (root / name).symlink_to(ROOT / name)
    return SimpleNamespace(id="create-plugin", root=root, data=tmp_path / "data", manifest={"uses": ["agents"]},
                           agents=Agents(), lock=lambda _name: nullcontext())


@pytest.fixture
def client(context):
    return client_for(creator_engine.make_router(context))


def client_for(router):
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def panel(panel_id, zone="main", **changes):
    return {"id": panel_id, "title": panel_id.title(), "zone": zone, "summary": "About it.", "instruction": f"Do {panel_id}.",
            "blocks": [], "hidden": False, "each": False, **changes}


def design(*panels, **changes):
    return {"version": 1, "name": "My Desk", "templateId": "story-studio", "themeId": "paper", "applied": None,
            "pages": [{"id": "home", "label": "Home", "grid": "triad", "panels": list(panels or [panel("cast", "left"), panel("plot")])}],
            **changes}


def ask(client, turn, fill=("cast", "plot"), **changes):
    return client.post("/builder", json={"turn": f"turn-{turn:04}", "design": design(), "fill": list(fill), "loadout": None,
                                         "chat": None, "answer": None, "document": None, **changes})


TEXT = [{"type": "text", "text": "Hello"}]
WRITTEN = {"blocks": TEXT, "each": False, "title": None}


def filled(*panels, question=None):
    return {"panels": [{"id": name, "blocks": TEXT} for name in panels], "question": question}


def test_running_the_engine_leaves_the_plugins_files_as_they_were_approved(tmp_path):
    """Kollab turns a plugin off when its files change after the approval, and a cached module is a change."""
    folder = tmp_path / "python"
    folder.mkdir()
    for name in ("creator_engine.py", "panel_engine.py"):
        (folder / name).write_bytes((ROOT / "python" / name).read_bytes())
    # A process of its own: the test run itself writes no caches, Kollab does.
    code = ("import sys, types; sys.dont_write_bytecode = False; path = sys.argv[1]; module = types.ModuleType('engine'); "
            "module.__file__ = path; exec(compile(open(path).read(), path, 'exec'), module.__dict__)")
    env = {key: value for key, value in os.environ.items() if key != "PYTHONDONTWRITEBYTECODE"}
    subprocess.run([sys.executable, "-c", code, str(folder / "creator_engine.py")], check=True, env=env, timeout=60)
    assert sorted(path.name for path in tmp_path.rglob("*")) == ["creator_engine.py", "panel_engine.py", "python"]


# One agent -----------------------------------------------------------------------------------------------------------


def test_the_same_agent_gets_every_later_choice_with_the_whole_design(client, context):
    started = ask(client, 1).json()
    assert (started["state"], started["fill"]) == ("working", ["cast", "plot"])
    context.agents.reply(filled("cast", "plot"))
    done = client.get("/builder").json()
    assert (done["state"], done["panels"]) == ("done", {"cast": WRITTEN, "plot": WRITTEN})

    changed = design(panel("cast", "right"), themeId="lagoon")
    changed["pages"][0]["grid"] = "split"
    second = ask(client, 2, fill=[], design=changed).json()
    assert second["session"] == started["session"]
    assert [sent["kind"] for sent in context.agents.sent] == ["run", "resume"]
    told = json.loads(context.agents.sent[1]["brief"])
    assert (told["template"], told["color"], told["fill"]) == ("story-studio", "lagoon", [])
    assert told["pages"] == [{"title": "Home", "columns": 2, "panels": [
        {"id": "cast", "title": "Cast", "place": "right, wide", "purpose": "Do cast."}]}]


def test_a_new_look_does_not_start_an_agent_when_the_last_one_has_left(client, context):
    first = ask(client, 1).json()
    context.agents.reply(filled("cast", "plot"))
    client.get("/builder")
    context.agents.refuse_resume = Refused("The agent left", 409)
    assert ask(client, 2, fill=[], design=design(panel("cast"), themeId="lagoon")).json()["turn"] == first["turn"]
    assert [sent["kind"] for sent in context.agents.sent] == ["run"]
    assert ask(client, 3, fill=["cast"]).json()["state"] == "working", "the next task gets a new one"
    assert [sent["kind"] for sent in context.agents.sent] == ["run", "run"]


def test_the_agent_has_no_tools_and_its_own_short_instructions(client, context):
    ask(client, 1)
    sent = context.agents.sent[0]
    assert (sent["tools"], sent["approval"], sent["allow_resume"]) == ([], "ask", True)
    folder = Path(sent["folder"])
    assert folder.parent == (context.data / "creator-projects").resolve()
    agent = folder / ".kollab/agents" / sent["agent"]
    assert json.loads((agent / "agent.json").read_text())["tools"] == []
    assert len((agent / "system_prompt.md").read_text()) < 4000


def test_an_agent_that_left_is_replaced_and_the_new_one_gets_the_same_request(client, context):
    ask(client, 1)
    context.agents.reply(filled("cast", "plot"))
    client.get("/builder")
    context.agents.refuse_resume = Refused("Previous turn is not available for an answer", 409)
    assert ask(client, 2, fill=["plot"]).json()["state"] == "working"
    assert [sent["kind"] for sent in context.agents.sent] == ["run", "run"]
    assert json.loads(context.agents.sent[1]["brief"])["fill"] == ["plot"]


def test_another_model_gets_its_own_agent(client, context):
    ask(client, 1)
    context.agents.reply(filled("cast", "plot"))
    client.get("/builder")
    ask(client, 2, loadout="Everyday")
    assert [sent["kind"] for sent in context.agents.sent] == ["run", "run"]
    assert context.agents.closed == ["run-1"] and context.agents.sent[1]["loadout"] == "Everyday"


def test_a_busy_agent_is_not_asked_twice_and_a_repeated_request_is_not_a_second_one(client, context):
    first = ask(client, 1).json()
    assert ask(client, 1).json() == first
    refused = ask(client, 2)
    assert refused.status_code == 409 and "busy" in refused.json()["detail"]
    assert len(context.agents.sent) == 1


# Questions, failures, stopping ---------------------------------------------------------------------------------------


def test_a_question_waits_on_its_panel_while_the_others_go_on(client, context):
    ask(client, 1)
    context.agents.reply(filled("plot", question={"panel": "cast", "text": "Whose cast?", "choices": ["Book one", "Book two"]}))
    state = client.get("/builder").json()
    assert state["panels"] == {"plot": WRITTEN}
    assert state["questions"] == {"cast": {"text": "Whose cast?", "choices": ["Book one", "Book two"], "document": None}}

    ask(client, 2, fill=["plot"])
    context.agents.reply(filled("plot"))
    assert "cast" in client.get("/builder").json()["questions"]

    answered = ask(client, 3, fill=["cast"], answer={"panel": "cast", "text": "Book two"}).json()
    assert answered["questions"] == {}
    told = json.loads(context.agents.sent[-1]["brief"])
    assert told["answer"] == {"panel": "cast", "question": "Whose cast?", "text": "Book two"}
    context.agents.reply(filled("cast"))
    client.get("/builder")
    late = ask(client, 4, fill=["cast"], answer={"panel": "cast", "text": "Book one"})
    assert late.status_code == 409 and "not waiting" in late.json()["detail"]


@pytest.mark.parametrize("reply", [
    "Sure, here you go!", "", "{}", {"panels": [], "question": None}, {"panels": [{"id": "cast", "blocks": [{"type": "script", "text": "x"}]}]},
    {"panels": [{"id": "someone-else", "blocks": TEXT}]}, {"panels": "all of them"},
    {"panels": [], "question": {"panel": "nowhere", "text": "Which?"}},
])
def test_a_reply_kollab_cannot_use_fails_in_plain_words_and_the_agent_can_be_asked_again(client, context, reply):
    ask(client, 1)
    context.agents.reply(reply)
    state = client.get("/builder").json()
    assert (state["state"], state["panels"]) == ("failed", {})
    assert state["message"] == "The agent did not answer in the form Kollab needs. Ask again."
    ask(client, 2)
    assert context.agents.sent[-1]["kind"] == "resume"


@pytest.mark.parametrize("around", ["```json\n%s\n```", "Here it is:\n%s\nEnjoy!", "%s"])
def test_words_or_a_fence_around_the_reply_do_not_lose_it(client, context, around):
    ask(client, 1)
    context.agents.reply(around % json.dumps(filled("cast", "plot")))
    assert client.get("/builder").json()["state"] == "done"


@pytest.mark.parametrize("status, words", [
    ("capped", "250,000 token limit"), ("timeout", "4 hour limit"), ("failed", "The agent stopped: no credit left"),
])
def test_the_person_reads_why_the_agent_stopped(client, context, status, words):
    ask(client, 1)
    context.agents.runs["run-1"].update(status=status, error="no credit\nleft" if status == "failed" else "")
    state = client.get("/builder").json()
    assert state["state"] == "failed" and words in state["message"]


def test_a_refused_start_says_why_and_keeps_nothing_running(client, context):
    context.agents.refuse_run = Refused("create-plugin reached its daily token limit", 429)
    refused = ask(client, 1)
    assert refused.status_code == 429
    assert refused.json()["detail"] == "create-plugin reached its daily token limit. Ask again later."
    assert client.get("/builder").json()["state"] == "idle"


def test_stopping_is_only_stopped_once_the_agent_is_gone(client, context):
    ask(client, 1)
    assert client.delete("/builder").json()["state"] == "stopping"
    context.agents.runs["run-1"]["cancellation_confirmed"] = True
    assert client.get("/builder").json()["state"] == "stopped"
    ask(client, 2)
    assert context.agents.sent[-1]["kind"] == "run"


def test_the_next_request_does_not_wait_for_a_stopped_agent_to_leave(client, context):
    ask(client, 1)
    assert client.delete("/builder").json()["state"] == "stopping"
    assert ask(client, 2).json()["state"] == "working"
    assert [sent["kind"] for sent in context.agents.sent] == ["run", "run"]


# The model and the chat ----------------------------------------------------------------------------------------------


def chat(**profile):
    async def history(limit=None):
        return {"history": [{"role": "system", "content": "SECRET SYSTEM"}, {"role": "user", "content": "My novel is called Book."},
                            {"role": "assistant", "content": "Nice."}, {"role": "tool", "content": "TOOL"}]}
    return SimpleNamespace(device="", workspace=profile.pop("workspace", ""), get_history_nonblocking=history, profile=SimpleNamespace(
        **{"name": "openai-oauth", "model": "gpt-x", "effort": "high", "provider": "openai", "description": "", **profile}))


def test_the_open_chats_model_builds_and_gets_what_was_said_there(client, context, monkeypatch, tmp_path):
    book = tmp_path / "book"
    (book / "chapters").mkdir(parents=True)
    (book / "outline.md").write_text("private text")
    (book / ".env").write_text("KEY=1")
    monkeypatch.setattr(server, "get_session_registry", lambda: {"chat-1": chat(workspace=str(book))})
    ask(client, 1, chat="chat-1")
    sent = context.agents.sent[0]
    assert (sent["loadout"], sent["model"], sent["effort"]) == ("openai-oauth", "gpt-x", "high")
    about = json.loads(sent["brief"])["about"]
    assert about == {"folder": "book", "chat": [
        {"from": "person", "text": "My novel is called Book."}, {"from": "agent", "text": "Nice."}]}


def test_another_model_never_gets_the_chat(client, context, monkeypatch):
    monkeypatch.setattr(server, "get_session_registry", lambda: {"chat-1": chat()})
    ask(client, 1, loadout="Everyday")
    assert "Book" not in context.agents.sent[0]["brief"]


def test_the_choices_leave_out_what_cannot_run_and_say_why(client, monkeypatch):
    monkeypatch.setattr(server, "get_session_registry", lambda: {"chat-1": chat(provider="acp", description="Codex")})
    choices = client.get("/loadouts?chat=chat-1").json()
    assert (choices["default"], choices["loadouts"]) == ("Everyday", [{"name": "Everyday", "model": "model-a"}])
    assert "Codex" in choices["chat"]["problem"]
    assert ask(client, 1, chat="chat-1").status_code == 422
    assert ask(client, 1, loadout="Harness").status_code == 422


# The design ----------------------------------------------------------------------------------------------------------


def test_the_design_survives_and_two_windows_do_not_overwrite_each_other(client, context):
    empty = client.get("/design").json()
    assert empty["design"] is None
    saved = client.put("/design", json={"design": design(), "revision": empty["revision"]})
    assert saved.status_code == 200
    again = client_for(creator_engine.make_router(context)).get("/design").json()
    assert (again["design"], again["revision"]) == (design(), saved.json()["revision"])
    other = client.put("/design", json={"design": design(name="Other"), "revision": empty["revision"]})
    assert other.status_code == 409


@pytest.mark.parametrize("bad", [
    {"version": 2}, {"themeId": "neon"}, {"pages": []}, {"extra": 1}, {"templateId": "../x"}, {"name": "x" * 81}, {"applied": "no"},
    {"pages": [{"id": "home", "label": "Home", "grid": "triad", "panels": [panel("a"), panel("a")]}]},
    {"pages": [{"id": "home", "label": "Home", "grid": "five", "panels": []}]},
    {"pages": [{"id": "home", "label": "Home", "grid": "triad", "panels": [panel("a", "top")]}]},
    {"pages": [{"id": "home", "label": "Home", "grid": "triad", "panels": [panel("a", blocks=[{"type": "html", "text": "<b>"}])]}]},
    {"pages": [{"id": "home", "label": "Home", "grid": "triad", "panels": [panel("a", blocks=[{"type": "table", "columns": ["A", "B"], "rows": [["1"]]}])]}]},
])
def test_a_design_that_would_not_draw_is_refused(bad):
    with pytest.raises(panel_engine.Problem):
        panel_engine.clean_design({**design(), **bad})


def test_a_long_design_still_fits_one_request():
    big = design(*[panel(f"p{n}", instruction="x" * 990, blocks=[{"type": "text", "text": "y" * 3000}]) for n in range(50)])
    text = panel_engine.request_text(big, ["p1", "p2"])
    assert len(text) <= panel_engine.MAX_MESSAGE
    assert [entry["id"] for entry in json.loads(text)["pages"][0]["panels"]] == ["p1", "p2"]


# Documents -----------------------------------------------------------------------------------------------------------

BOOK = "# Book\n\n## Chapter 1\nAda opens the shop.\n### Later\nRain.\n\n## Chapter 2\nSam calls.\n\n## Chapter 1\nA second first chapter.\n"
ONE = {"file": "draft/book.md", "heading": "Chapter 1", "nth": 0}
TWO = {"file": "draft/book.md", "heading": "Chapter 2", "nth": 0}


@pytest.fixture
def book(client, monkeypatch, tmp_path):
    folder = tmp_path / "book"
    (folder / "draft").mkdir(parents=True)
    (folder / ".secret").mkdir()
    (folder / "draft/book.md").write_text(BOOK)
    (folder / ".secret/keys.md").write_text("key")
    (folder / "photo.png").write_bytes(b"x")
    (tmp_path / "outside.md").write_text("not yours")
    (folder / "link.md").symlink_to(tmp_path / "outside.md")
    monkeypatch.setattr("kollabor_engine.workspace_folder._roots", lambda: iter([os.path.join(os.path.realpath(tmp_path), "")]))
    monkeypatch.setattr(server, "get_session_registry", lambda: {"chat-1": chat(workspace=str(folder))})
    assert client.put("/library", json={"chat": "chat-1"}).json() == {"folder": "book", "chatFolder": None, "files": ["draft/book.md"]}
    return folder / "draft/book.md"


def opened(client, document):
    return client.post("/document/open", json={"document": document}).json()


def test_one_chapter_is_opened_and_saved_and_the_rest_of_the_file_stays_as_it_was(client, context, book):
    chapter = opened(client, ONE)
    assert chapter["text"] == "## Chapter 1\nAda opens the shop.\n### Later\nRain.\n\n"
    saved = client.put("/document", json={"document": ONE, "text": "## Chapter 1\nAda closes the shop.", "sha": chapter["sha"]})
    assert saved.status_code == 200, saved.text
    assert book.read_text() == BOOK.replace("Ada opens the shop.\n### Later\nRain.\n\n", "Ada closes the shop.\n\n")
    assert opened(client, TWO)["text"] == "## Chapter 2\nSam calls.\n\n"
    assert opened(client, {**ONE, "nth": 1})["text"] == "## Chapter 1\nA second first chapter.\n"
    kept = [path.read_text() for path in (context.data / "versions").rglob("*book.md")]
    assert kept == [BOOK], "the file from before the save is kept"


def test_a_save_never_goes_over_a_change_from_elsewhere(client, book):
    chapter = opened(client, ONE)
    book.write_text(BOOK.replace("opens", "sells"))
    refused = client.put("/document", json={"document": ONE, "text": "## Chapter 1\nMine.", "sha": chapter["sha"]})
    assert refused.status_code == 409 and "changed on disk" in refused.json()["detail"]
    assert "Ada sells" in book.read_text()
    other = opened(client, TWO)
    book.write_text(book.read_text().replace("sells", "rents"))
    assert client.put("/document", json={"document": TWO, "text": other["text"] + "More.\n", "sha": other["sha"]}).status_code == 200


def test_a_renamed_chapter_keeps_what_belongs_to_it(client, book):
    chapter = opened(client, TWO)
    client.put("/document/notes", json={"document": TWO, "panel": "locked", "text": "Sam stays."})
    saved = client.put("/document", json={"document": TWO, "text": "## The Call\nSam calls.\n", "sha": chapter["sha"]}).json()
    assert saved["document"] == {**TWO, "heading": "The Call"}
    assert opened(client, saved["document"])["about"]["notes"] == {"locked": "Sam stays."}
    lost = client.put("/document", json={"document": saved["document"], "text": "No heading.", "sha": saved["sha"]})
    assert lost.status_code == 422 and "heading" in lost.json()["detail"]


def test_windows_line_ends_survive(client, book):
    book.write_bytes(BOOK.replace("\n", "\r\n").encode())
    chapter = opened(client, TWO)
    assert "\r" not in chapter["text"]
    client.put("/document", json={"document": TWO, "text": "## Chapter 2\nSam writes.\n\n", "sha": chapter["sha"]})
    assert book.read_bytes() == BOOK.replace("calls", "writes").replace("\n", "\r\n").encode()


@pytest.mark.parametrize("file", ["../outside.md", "/etc/hosts", "link.md", ".secret/keys.md", "photo.png", "draft", "draft/../../outside.md", "gone.md"])
def test_nothing_outside_the_folder_is_opened_or_written(client, book, tmp_path, file):
    document = {"file": file, "heading": None, "nth": 0}
    assert client.post("/document/open", json={"document": document}).status_code in (403, 404)
    assert client.put("/document", json={"document": document, "text": "x", "sha": "0"}).status_code in (403, 404)
    assert (tmp_path / "outside.md").read_text() == "not yours"


def test_only_the_person_at_this_computer_gets_the_files(client, book):
    far = {"x-far-away": "1"}
    assert client.get("/library", headers=far).status_code == 403
    assert client.post("/document/open", json={"document": ONE}, headers=far).status_code == 403
    assert client.put("/document", json={"document": ONE, "text": "x", "sha": "0"}, headers=far).status_code == 403


def test_a_text_file_without_markdown_has_chapters_too():
    text = "Book\n\nChapter One\nA.\n\nPrologue\nB. Part of the text says chapter.\n"
    assert [title for _at, _depth, title in panel_engine.headings(text)] == ["Chapter One", "Prologue"]


LIST = {"id": "cast", "blocks": [{"type": "documents", "items": [
    {"title": "One", "file": "draft/book.md", "heading": "Chapter 1"}, {"title": "Two", "file": "draft/book.md", "heading": "Chapter 2"},
    {"title": "One Again", "file": "draft/book.md", "heading": "Chapter 1"}, {"title": "Made Up", "file": "draft/book.md", "heading": "Chapter 9"}]}]}


def test_the_agent_sees_the_folder_and_its_list_holds_only_what_is_there(client, context, book):
    ask(client, 1)
    assert json.loads(context.agents.sent[0]["brief"])["files"] == [
        {"file": "draft/book.md", "headings": ["Book", "Chapter 1", "Later", "Chapter 2", "Chapter 1"]}]
    context.agents.reply({"panels": [LIST, {"id": "plot", "title": "Editor", "blocks": [{"type": "editor"}]}]})
    panels = client.get("/builder").json()["panels"]
    assert panels["cast"]["blocks"][0]["items"] == [{"title": "One", **ONE}, {"title": "Two", **TWO}, {"title": "One Again", **ONE, "nth": 1}]
    assert panels["plot"] == {"blocks": [{"type": "editor"}], "each": False, "title": "Editor"}


def test_a_panel_about_the_open_chapter_gets_that_chapter_the_story_and_the_notes(client, context, book):
    items = [{"title": "One", **ONE}, {"title": "Two", **TWO}]
    page = design(panel("list", "left", blocks=[{"type": "documents", "items": items}]), panel("edit", blocks=[{"type": "editor"}]),
                  panel("outline", "right", each=True), panel("locked", "right", title="Do Not Touch", blocks=[{"type": "notes"}]))
    client.put("/document/notes", json={"document": TWO, "panel": "locked", "text": "Sam stays in Phoenix."})
    assert ask(client, 1, fill=["outline"], design=page, document=ONE).json()["document"] == ONE
    told = json.loads(context.agents.sent[0]["brief"])
    assert told["document"] == {"title": "One", "text": opened(client, ONE)["text"]}
    assert told["story"] == [{"title": "Two", "start": "## Chapter 2\nSam calls.\n\n"}]
    assert told["notes"] == [{"panel": "Do Not Touch", "document": "Two", "text": "Sam stays in Phoenix."}]

    context.agents.reply({"panels": [{"id": "outline", "each": True, "blocks": TEXT}]})
    assert client.get("/builder").json()["panels"]["outline"]["each"] is True
    kept = opened(client, ONE)
    assert (kept["about"]["panels"]["outline"]["blocks"], kept["about"]["panels"]["outline"]["of"]) == (TEXT, kept["sha"])
    assert opened(client, TWO)["about"]["panels"] == {}, "each chapter has its own"

    ask(client, 2, fill=["outline"], design=page, document=TWO)
    assert [sent["kind"] for sent in context.agents.sent] == ["run", "run"], "each chapter is a task of its own"


# Plugins made from it ------------------------------------------------------------------------------------------------


def test_a_made_plugin_is_kollabs_own_files_plus_the_design(client, context):
    body = {"design": design(panel("cast", blocks=TEXT)), "includeAgents": True}
    made = client.post("/made", json=body)
    assert made.status_code == 200, made.text
    folder = Path(made.json()["path"])
    assert (folder / "python/panel_engine.py").read_bytes() == (ROOT / "python/panel_engine.py").read_bytes()
    assert json.loads((folder / "design.json").read_text())["pages"][0]["panels"][0]["blocks"] == TEXT
    assert client.post("/made", json=body).json() == made.json()
    listed = client.get("/made").json()["plugins"]
    assert [(plugin["name"], plugin["pages"], plugin["panels"], plugin["uses"]) for plugin in listed] == [("My Desk", 1, 1, ["agents"])]
    assert client.get(f"/made/{made.json()['id']}").json()["design"]["name"] == "My Desk"
    (folder / "design.json").write_text("{}")
    assert client.get(f"/made/{made.json()['id']}").status_code == 409


def test_a_plugin_with_documents_says_so_and_knows_the_folder(client, context, book, tmp_path):
    page = design(panel("list", blocks=[{"type": "documents", "items": [{"title": "One", **ONE}]}]))
    made = client.post("/made", json={"design": page, "includeAgents": True}).json()
    assert made["uses"] == json.loads((ROOT / "kollab-plugin.json").read_text())["uses"]
    folder = Path(made["path"])
    context = SimpleNamespace(id=made["id"], root=folder, data=tmp_path / "made-data", manifest={"uses": made["uses"]}, agents=Agents(), lock=lambda _name: nullcontext())
    assert opened(client_for(panel_engine.make_router(context)), ONE)["text"].startswith("## Chapter 1")


def test_a_made_plugin_starts_with_what_was_written_about_each_chapter(client, context, book, tmp_path):
    layout = design(panel("list", blocks=[{"type": "documents", "items": [{"title": "One", **ONE}]}]), panel("write", blocks=[{"type": "editor"}]),
                    panel("settled", blocks=[{"type": "notes"}], hidden=True), name="Desk")
    for name in ("settled", "removed"):
        client.put("/document/notes", json={"document": ONE, "panel": name, "text": "Never explain the lamp."}).raise_for_status()
    made = client.post("/made", json={"design": layout, "includeAgents": True}).json()
    before = {path: path.read_bytes() for path in Path(made["path"]).rglob("*") if path.is_file()}

    desk = client_for(panel_engine.make_router(SimpleNamespace(id=made["id"], root=Path(made["path"]), data=tmp_path / "made-data",
                                                               manifest={"uses": made["uses"]}, agents=Agents(), lock=lambda _name: nullcontext())))
    assert opened(desk, ONE)["about"]["notes"] == {"settled": "Never explain the lamp."}, "a panel that is gone leaves nothing behind"
    desk.put("/document/notes", json={"document": ONE, "panel": "settled", "text": "Mine now."}).raise_for_status()
    assert opened(desk, ONE)["about"]["notes"] == {"settled": "Mine now."}
    assert before == {path: path.read_bytes() for path in before}, "the approved files stay as they are"


def test_a_plugin_needs_a_name(client):
    unnamed = client.post("/made", json={"design": design(name=" "), "includeAgents": False})
    assert unnamed.status_code == 422 and unnamed.json()["detail"] == "Give the plugin a name first."


@pytest.mark.parametrize("agents", [True, False])
def test_the_made_plugin_runs_on_the_same_engine(client, tmp_path, agents):
    folder = Path(client.post("/made", json={"design": design(), "includeAgents": agents}).json()["path"])
    manifest = json.loads((folder / "kollab-plugin.json").read_text())
    assert manifest["uses"] == (["agents"] if agents else [])
    made = SimpleNamespace(id=manifest["id"], root=folder, data=tmp_path / "made-data", manifest=manifest, agents=Agents(),
                           lock=lambda _name: nullcontext())
    page = client_for(panel_engine.make_router(made))
    first = page.get("/design").json()
    assert first["design"] == design()
    assert page.put("/design", json={"design": design(name="Renamed"), "revision": first["revision"]}).status_code == 200
    assert page.get("/design").json()["design"]["name"] == "Renamed"
    assert ask(page, 1).status_code == (200 if agents else 404)
