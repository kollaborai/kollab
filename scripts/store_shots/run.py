"""Make every App Store and Google Play picture again (docs/store/screenshots.md).

  python scripts/store_shots/run.py [--out <folder>] [--keep]

It starts a throwaway Kollab: six agents that work on a bakery's website, with a script as their model. Then
store-screenshots.mjs photographs the phone screens and lays each one out with a headline. --keep leaves the
throwaway Kollab running, to work on the pictures: it prints the command that shoots them again.
Needs macOS (the iPhone's font), Google Chrome, and `npm ci` done in packages/kollabor-webui/frontend.
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FRONTEND = REPO / "packages/kollabor-webui/frontend"
sys.path.insert(0, str(HERE.parent / "readme_shots"))
import demo_model  # noqa: E402
import run as readme  # noqa: E402

LEAD = "koordinator"
# Each agent's look, in the words of the Appearance page. The pictures draw the same characters around the phone.
TEAM = json.loads((HERE / "team.json").read_text())
stage = 0
finish = threading.Event()  # lets the agents that are still at work end their turn


def lead_says(text: str, result: bool) -> str:
    """Koordinator's part of the story: plan, have it built, have it checked, publish."""
    global stage, finish
    if "sketch" in text and not result:  # the story starts, for the second time too with --keep
        stage = 0
        finish.set()
        finish = threading.Event()
    cues = [
        ("sketch" in text and not result,
         "Love it. Lapis builds the page, then Ruby checks it.\n"
         '<hub_msg to="lapis" wait="true">Build the menu page from the sketch.</hub_msg>'),
        ("[hub:lapis->koordinator]" in text,
         "That was quick. Ruby is next.\n"
         '<hub_msg to="ruby" wait="true">Check the menu page on a phone and a laptop.</hub_msg>'),
        ("[hub:ruby->koordinator]" in text, "Your menu page is ready. Want me to publish it?"),
        ("yes" in text and not result, "Publishing it now.\n<terminal>./publish</terminal>"),
        (result, "It is live. Enjoy your lunch."),
    ]
    if stage < len(cues) and cues[stage][0]:
        stage += 1
        return cues[stage - 1][1]
    return ""


def answer(route: str, body: dict) -> str:
    """The model of every agent. Its name is the first part of the address its profile calls."""
    agent, last = route.strip("/").split("/")[0], body["messages"][-1]
    text = demo_model.text_of(last).lower()
    result = last.get("role") == "tool" or "tool result: [terminal]" in text
    if agent == LEAD:
        return lead_says(text, result)
    if agent == "lapis" and result:
        return "Built it. Six pastries with photos and prices, and your opening hours on top."
    if agent == "lapis" and "build the menu" in text:
        return "<terminal>git diff --stat</terminal>"
    if agent == "ruby" and result:
        time.sleep(8)  # the first picture is taken while she checks
        return "It looks right on a phone and a laptop. All 12 checks pass."
    if agent == "ruby" and "check the menu" in text:
        return "<terminal>./check</terminal>"
    if "keep going" in text:  # a long job, so the agent list shows a team at work: two type and two think
        if agent in ("lapis", "amethyst"):
            return "<terminal>sleep 90</terminal>"
        finish.wait()
    return "All done."


def settings(model_port: int) -> dict:
    shell_env = {"USER": "alex", "HOSTNAME": "studio", "BASH_SILENCE_DEPRECATION_WARNING": "1"}
    model = {"provider": "custom", "model": "local-model", "api_key": "local-only", "supports_tools": True}
    profiles = {name: {**model, "base_url": f"http://127.0.0.1:{model_port}/{name}/v1"} for name in TEAM}
    return {
        "application": {"setup_completed": True},
        "plugins": {"hub": {"enabled": True, "user_name": "Alex", "arrival_wake": "none"}},
        "kollabor": {
            "permissions": {"approval_mode": "trust_all"},
            "updates": {"check_enabled": False},
            "code": {"terminal": {"shell": "/bin/bash", "login": False, "pass_kollab_env": True, "env_set": shell_env}},
            "llm": {"active_profile": LEAD, "default_profile": LEAD, "profiles": profiles,
                    "loadouts": {name: {"provider_profile": name, "model": "local-model"} for name in TEAM}},
        },
    }


def looks(project: Path) -> dict:
    # An agent's look is kept under its name, and under its name at its folder.
    saved = {key: {"hair": "none", "fur": "none", **look, "avatar": {"kind": "gem"}}
             for name, look in TEAM.items() for key in (name, f"{name}@{project}")}
    return {"season": "none", "gems": saved}  # no season: a Halloween hat would date the pictures


def open_bakery(project: Path) -> None:
    """The bakery's website: three commits, and today's work not committed yet."""
    shutil.copytree(HERE / "bakery", project, ignore=shutil.ignore_patterns("before", "menu.html"))
    today = (project / "site/styles.css").read_text()
    shutil.copy(HERE / "bakery/before/styles.css", project / "site/styles.css")

    def commit(message: str, *files: str) -> None:
        subprocess.run(["git", "add", *files], cwd=project, check=True)
        subprocess.run(["git", "-c", "user.name=Alex", "-c", "user.email=alex@example.com", "commit", "-qm", message],
                       cwd=project, check=True)

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=project, check=True)
    commit("Open the bakery website", "README.md", "site")
    commit("Check every page before it goes out", "check")
    commit("Publish with one command", "publish")
    (project / "site/styles.css").write_text(today)
    shutil.copy(HERE / "bakery/site/menu.html", project / "site/menu.html")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=REPO / "docs/store/screenshots")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin" or not (FRONTEND / "node_modules/.bin/vite").exists():
        raise SystemExit(__doc__)
    for stop in (signal.SIGINT, signal.SIGTERM):  # any way it is stopped, it cleans up below
        signal.signal(stop, signal.default_int_handler)
    parent = readme.scratch_parent(Path.home())
    parent.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="store-shots-", dir=parent))
    home, state, project = work / "home", work / "home/.kollab-dev/.kollab", work / "home/.kollab-dev/sites/crumb"
    for folder in ("hub", "mcp"):
        (state / folder).mkdir(parents=True)
    (state / "mcp/mcp_settings.json").write_text('{"servers": {}}')  # the default one downloads a package per agent
    open_bakery(project)
    ports: set[int] = set()
    model_port, engine_port, web_port = (readme.free_port(ports) for _ in range(3))
    (state / "config.json").write_text(json.dumps(settings(model_port)))
    (state / "hub/appearance.json").write_text(json.dumps(looks(project)))
    (state / "connect-guide-seen").touch()
    (home / ".kollab-dev/.bashrc").write_text("PS1='\\[\\e[1;32m\\]crumb\\[\\e[0m\\] $ '\n")
    shutil.copy(home / ".kollab-dev/.bashrc", home / ".bashrc")
    (work / "shim").mkdir()
    (work / "shim/sitecustomize.py").write_text("import socket\nsocket.gethostname = lambda: 'studio'\n")
    source = [work / "shim", REPO, *sorted(REPO.glob("packages/*/src"))]
    env = readme.environment(home, project, os.pathsep.join(map(str, source)))
    env["KOLLAB_ENGINE_URL"] = f"http://127.0.0.1:{engine_port}"

    demo_model.answer = answer
    model = demo_model.ThreadingHTTPServer(("127.0.0.1", model_port), demo_model.Handler)
    model.handle_error = lambda *_: None  # agents that are stopped mid-turn hang up on it
    threading.Thread(target=model.serve_forever, daemon=True).start()
    processes: list[subprocess.Popen] = []

    def logged(name: str) -> dict:
        return {"stdin": subprocess.DEVNULL, "stdout": (work / f"{name}.log").open("w"), "stderr": subprocess.STDOUT}

    def start(name: str, *command: str, **extra: str) -> subprocess.Popen:
        processes.append(subprocess.Popen([sys.executable, *command], cwd=project, env={**env, **extra},
                                          start_new_session=True, **logged(name)))
        return processes[-1]

    try:
        print("Building the web UI", flush=True)
        subprocess.run(["node", "scripts/build.mjs", "--outDir", str(work / "dist")], cwd=FRONTEND, check=True,
                       **logged("build"))
        engine = start("engine", "-m", "kollabor_engine", "serve", "--port", str(engine_port))
        readme.wait_http(f"http://127.0.0.1:{engine_port}/health", engine)
        web = start("web", "-c", "from kollabor_webui import main; main()", KOLLAB_WEBUI_PORT=str(web_port),
                    KOLLAB_FRONTEND_DIST=str(work / "dist"))
        readme.wait_http(f"http://127.0.0.1:{web_port}/api/config", web)
        for name in TEAM:
            print("Starting", name, flush=True)
            agent = [sys.executable, str(REPO / "main.py"), "--as", name, "--llm", name, "--detached"]
            subprocess.run(agent, cwd=project, env=env, check=True, timeout=180, **logged(name))
        command = ["node", "scripts/store-screenshots.mjs", f"http://127.0.0.1:{web_port}", str(args.out.resolve())]
        if args.keep:
            print(f"cd {FRONTEND} && {' '.join(command)}\nPress Control-C to stop it all.", flush=True)
            while True:
                time.sleep(3600)
        subprocess.run(command, cwd=FRONTEND, check=True)
    except KeyboardInterrupt:
        pass
    except Exception:
        for log in sorted(work.glob("*.log")):
            print(f"== {log.name}\n{log.read_text()[-1500:]}", file=sys.stderr)
        raise
    finally:
        finish.set()
        readme.terminate_owned(home, processes)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
