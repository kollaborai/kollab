"""The relay's updater removes the old releases it made, and never one that is still in use (#3014)."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "relay" / "autoupdate.sh"
RELEASES = [f"2026010{day}-120000-pypi-0.{day}.0" for day in range(1, 7)]  # oldest first
OLD, NEWEST = RELEASES[:3], RELEASES[3:]
TOOLS = {
    "flock": "exit 0",
    "sleep": "exit 0",
    # Root reads what the updater's own user cannot.
    "sudo": '[ ! -e "$STATE/no-sudo" ] || exit 1; [ "$1" = -n ] && shift; '
    '[ "$1" != "$PYTHON" ] || chmod u+r "$STATE"/proc/41/* 2>/dev/null; exec "$@"',
    "systemctl": "exit 0",
    "systemd-analyze": '[ ! -e "$STATE/no-unit-paths" ] || exit 1; '
    'if [ "$1" = --user ]; then echo "$STATE/user"; else echo "$STATE/missing"; echo "$STATE/system"; fi',
    "rm": 'case "$*" in *"$(cat "$STATE/stuck")"*) exit 1 ;; esac; exec /bin/rm "$@"',
    # PyPI has 0.9.0, and the relay's health is fine.
    "curl": '[ ! -e "$STATE/offline" ] || exit 6; case "$*" in *pypi*) echo \'{"info": {"version": "0.9.0"}}\' ;; '
    '*) echo \'{"status": "ok", "degraded": false}\' ;; esac',
    # Python's own venv command, only without the pip it would install, and with programs that do nothing.
    "python": 'if [ "$1 $2" = "-m venv" ]; then "$REAL_PYTHON" -c "import sys, venv; '
    'venv.EnvBuilder._setup_pip = lambda *_: None; venv.main(sys.argv[1:])" "$3" || exit 1; '
    'for tool in pip python; do rm -f "$3/bin/$tool"; printf "#!/bin/sh\\n" > "$3/bin/$tool"; '
    'chmod +x "$3/bin/$tool"; done; else exec "$REAL_PYTHON" "$@"; fi',
}
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="the updater is a bash script")


class Relay:
    def __init__(self, root):
        self.home, self.state, self.tools = root / "relay", root / "state", root / "bin"
        self.releases = self.home / "releases"
        self.dropin = self.state / "system/kollab-relay.service.d/source-v2.conf"
        for folder in (self.releases, self.tools):
            folder.mkdir(parents=True)
        for name in ("system/kollab-relay.service.d", "user", "proc/41/fd", "proc/42", "proc/44"):
            (self.state / name).mkdir(parents=True)
        for name, body in TOOLS.items():
            (self.tools / name).write_text(f"#!/bin/bash\n{body}\n", encoding="utf-8")
            (self.tools / name).chmod(0o755)
        (self.state / "stuck").write_text("no release", encoding="utf-8")
        # What a host can have beside that, and what stops nothing.
        for name, target in {"gone": "nowhere", "round": "system/round.service", "no-folder": "stuck/x"}.items():
            (self.state / f"system/{name}.service").symlink_to(self.state / target)
        (self.state / "system/masked.service").symlink_to("/dev/null")
        (self.state / "proc/44/cmdline").write_text(f"sh\0-c\0ls /{'long' * 99}/x y", encoding="utf-8")
        for name in RELEASES:
            self.release(name)
        self.dropin.write_text(self.names(RELEASES[-1]), encoding="utf-8")
        (self.home / "version").write_text("0.6.0\n", encoding="utf-8")
        (root / "runtime.json").write_text('{"bind_host": "127.0.0.1", "health_port": 1}', encoding="utf-8")
        self.env = {
            "PATH": f"{self.tools}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "HOME": str(root),
            "STATE": str(self.state),
            "RELAY_HOME": str(self.home),
            "RELAY_CONFIG": str(root / "runtime.json"),
            "DROPIN": str(self.dropin),
            "PROC": str(self.state / "proc"),
            "PYTHON": str(self.tools / "python"),
            "REAL_PYTHON": sys.executable,
        }

    def release(self, name):
        """A release as the script makes it: Python writes its command into pyvenv.cfg."""
        venv = self.releases / name / ".venv"
        (venv / "bin").mkdir(parents=True)
        (venv / "bin/kollab").write_text("a program", encoding="utf-8")
        (venv / "pyvenv.cfg").write_text(
            f"home = /usr/bin\ncommand = /usr/bin/python3 -m venv {venv}\n", encoding="utf-8"
        )
        (venv.parent / "pip.err").write_text("", encoding="utf-8")

    def names(self, release):
        return f"[Service]\nWorkingDirectory={self.releases / release}\n"

    def run(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env, capture_output=True, text=True, timeout=120)

    def left(self):
        return sorted(path.name for path in self.releases.iterdir())


@pytest.fixture
def relay(tmp_path):
    (tmp_path / "private").mkdir()
    yield Relay(tmp_path)
    (tmp_path / "private").chmod(0o700)  # a test can have closed it


def test_prune_keeps_the_newest_three_and_names_what_it_removed(relay):
    done = relay.run("--prune")
    assert done.returncode == 0, done.stderr
    assert relay.left() == NEWEST
    assert all(name in done.stdout for name in OLD) and "PyPI" not in done.stdout


@pytest.mark.parametrize(
    "file",
    [
        "state/system/another.service",
        "state/system/another.service.d/relay.conf",
        "state/user/mine.service",
        "state/proc/41/cmdline",
        "state/proc/41/environ",
        "state/proc/41/maps",
        "state/proc/41/mountinfo",
        "relay/dropin-backup-20260106-120000",
        "relay/rollback-20260105-abc1234.x1/dropin.conf",
        "relay/rollback-20260106-abc1234.x2/dropin.conf",
    ],
)
def test_prune_keeps_an_old_release_that_something_names(relay, tmp_path, file):
    (tmp_path / file).parent.mkdir(exist_ok=True)
    (tmp_path / file).write_text(relay.names(OLD[0]), encoding="utf-8")
    done = relay.run("--prune")
    assert done.returncode == 0, done.stderr
    assert relay.left() == [OLD[0], *NEWEST]


@pytest.mark.parametrize("link", ["cwd", "exe", "fd/7"])
def test_prune_keeps_an_old_release_that_a_process_has_open(relay, link):
    # Such a process can have any arguments.
    (relay.state / "proc/41" / link).symlink_to(relay.releases / OLD[0] / ".venv/bin/kollab")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


def test_root_looks_at_the_processes_of_other_users(relay):
    secret = relay.state / "proc/41/environ"
    secret.write_text(f"A=b\0VIRTUAL_ENV={relay.releases / OLD[0]}/.venv\0", encoding="utf-8")
    secret.chmod(0)
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


def test_prune_reads_a_unit_that_is_only_linked(relay, tmp_path):
    (tmp_path / "linked.service").write_text(relay.names(OLD[0]), encoding="utf-8")
    (relay.state / "system/linked.service").symlink_to(tmp_path / "linked.service")
    (relay.state / "system/loop.wants").symlink_to(relay.state / "system")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


@pytest.mark.parametrize("there", [True, False])
def test_prune_keeps_an_old_release_that_a_unit_is_linked_to(relay, there):
    unit = relay.releases / OLD[0] / ".venv/linked.service"
    if there:
        unit.write_text("[Service]\nExecStart=/bin/true\n", encoding="utf-8")
    (relay.state / "system/linked.service").symlink_to(unit)
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


@pytest.mark.parametrize(
    ("file", "says"),
    [
        ("system/x.service", "ExecStart=-{link}/.venv/bin/kollab relay run\n"),
        ("system/x.service", 'ExecStart=/bin/env "{link}/.venv/bin/kollab" relay run\n'),
        ("system/x.service", 'ExecStart={folder}/"my current relay"/.venv/bin/kollab relay run\n'),
        ("system/x.service", "WorkingDirectory={link}\n"),
        ("user/x.service", "ExecStart=%h/my current relay/.venv/bin/kollab relay run\n"),
        ("proc/41/cmdline", "python\0{link}/.venv/bin/kollab\0relay\0run\0"),
        ("proc/41/environ", "A=b\0PATH=/usr/bin:{link}/.venv/bin:/bin\0"),
    ],
)
def test_prune_follows_a_link_that_a_unit_or_a_process_names(relay, tmp_path, file, says):
    link = tmp_path / "my current relay"
    link.symlink_to(relay.releases / OLD[0])
    (relay.state / file).write_text(says.format(link=link, folder=tmp_path), encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


@pytest.mark.parametrize(
    "written",
    [
        lambda path: "".join(f"\\x{byte:02x}" for byte in path.encode()),
        lambda path: "".join(f"\\{byte:03o}" for byte in path.encode()),
        lambda path: "".join(f"\\u{ord(char):04x}" for char in path),
        lambda path: "".join(f"\\U{ord(char):08X}" for char in path),
        lambda path: re.sub(r"([\\\"'])", r"\\\1", path).replace(" ", "\\s"),
        lambda path: path.replace("\\", "\\\\").replace('"', '\\"').replace("  ", "\\\n "),
        lambda path: path.replace("\\", "\\\\").replace('"', '\\"').replace(" ", "\\\n # and \\\n;a note\n"),
    ],
    ids=["hexadecimal", "octal", "four digits", "eight digits", "signs", "two lines", "two lines and notes"],
)
def test_prune_reads_a_command_as_systemd_does(relay, tmp_path, written):
    link = tmp_path / "my  \"größte\" relay's-v1.0\\n $1 100%"
    link.symlink_to(relay.releases / OLD[0])
    path = f"{link}/.venv/bin/kollab".replace("%", "%%").replace("$", "$$")
    text = f'[Service]\nExecStart="{written(path)}" relay run\n'
    (relay.state / "system/x.service").write_text(text, encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


@pytest.mark.parametrize("written", ['"foo\\"bar"', "'foo\"bar'", '"foo"\\"bar', 'fo"o\\x22b"ar', "f'oo'\\042\"bar\""])
def test_prune_reads_quotes_inside_a_word_as_systemd_does(relay, tmp_path, written):
    (tmp_path / 'foo"bar').symlink_to(relay.releases / OLD[0])
    text = f"[Service]\nExecStart=/bin/env {tmp_path}/{written}/.venv/bin/kollab relay run\n"
    (relay.state / "system/x.service").write_text(text, encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


def test_prune_reads_a_folder_as_it_is_written(relay, tmp_path):
    # systemd reads a backslash as something else in commands only.
    (tmp_path / r"my\x2drelay").symlink_to(relay.releases / OLD[0])
    text = f"[Service]\nWorkingDirectory={tmp_path}/my\\x2drelay\n"
    (relay.state / "system/x.service").write_text(text, encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[0], *NEWEST]


def test_a_unit_that_systemd_cannot_read_either_does_not_stop_the_prune(relay):
    broken = b"ExecStart=/opt/\xff\\xzz\\999\\u12\\UFFFFFFFF\\"
    (relay.state / "system/x.service").write_bytes(broken)
    assert relay.run("--prune").returncode == 0
    assert relay.left() == NEWEST


def test_a_process_that_has_ended_names_nothing(relay):
    (relay.state / "proc/43").symlink_to(relay.state / "nowhere")
    # Linux says "Invalid argument" about the mounts of one that its parent has not collected yet, and about this.
    (relay.state / "proc/42/cwd").write_text("no link", encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == NEWEST


def test_only_the_last_backup_of_an_update_counts(relay):
    # Each update leaves one, so all of them together would keep every release.
    for day, name in enumerate(OLD, 2):
        (relay.home / f"dropin-backup-2026010{day}-120000").write_text(relay.names(name), encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [OLD[-1], *NEWEST]


def test_prune_leaves_what_the_script_did_not_make(relay, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "data").mkdir(parents=True)
    (relay.releases / "20250101-120000-pypi-0.0.1").symlink_to(elsewhere)
    (relay.releases / "20250102-120000-pypi-0.0.2").write_text("a file", encoding="utf-8")
    kept = ["20250101-120000-pypi-0.0.1", "20250102-120000-pypi-0.0.2"]
    # Other names, also when the rest looks like a release.
    for name in ("20250103-120000-abc1234", "20250104-120000-pypi-0.0.4-backup", "notes with spaces"):
        relay.release(name)
        kept.append(name)
    # The name of a release, but somebody else made the folder, copied it here or keeps a file in it.
    made, copied, used = (f"2025010{day}-120000-pypi-0.0.{day}" for day in (5, 6, 7))
    (relay.releases / made / ".venv").mkdir(parents=True)
    (relay.releases / made / ".venv/notes.txt").write_text("mine", encoding="utf-8")
    shutil.copytree(relay.releases / OLD[0], relay.releases / copied)
    relay.release(used)
    (relay.releases / used / "notes.txt").write_text("mine", encoding="utf-8")
    assert relay.run("--prune").returncode == 0
    assert relay.left() == sorted([*kept, made, copied, used, *NEWEST])
    assert (elsewhere / "data").is_dir()


def test_what_somebody_else_made_takes_no_place_of_the_newest_three(relay):
    others = [f"2999010{day}-120000-pypi-9.{day}.0" for day in range(1, 4)]
    for name in others:
        (relay.releases / name).mkdir()
    assert relay.run("--prune").returncode == 0
    assert relay.left() == [*NEWEST, *others]


def _unreadable(path):
    if os.geteuid() == 0:
        pytest.skip("root can read every file")
    path.touch()
    path.chmod(0)
    return path


@pytest.mark.parametrize(
    ("unknown", "make"),
    [
        ("unit folders", lambda relay: (relay.state / "no-unit-paths").touch()),
        ("root", lambda relay: (relay.state / "no-sudo").touch()),
        ("source-v2.conf", lambda relay: _unreadable(relay.dropin)),
        ("42/environ", lambda relay: _unreadable(relay.state / "proc/42/environ")),
        ("no processes", lambda relay: [shutil.rmtree(folder) for folder in (relay.state / "proc").iterdir()]),
        (
            "private/x.service",
            lambda relay: (relay.state / "system/x.service").symlink_to(
                _unreadable(relay.home.parent / "private") / "x.service"
            ),
        ),
        (
            "private/relay",
            lambda relay: (relay.state / "proc/42/cmdline").write_text(
                f"{_unreadable(relay.home.parent / 'private')}/relay/kollab", encoding="utf-8"
            ),
        ),
        (
            "private/relay",
            lambda relay: (relay.home.parent / "current").symlink_to(
                _unreadable(relay.home.parent / "private") / "relay"
            ) or (relay.state / "proc/42/environ").write_text(f"A={relay.home.parent}/current", encoding="utf-8"),
        ),
        ("dropin-backup-9", lambda relay: (relay.home / "dropin-backup-9").symlink_to(relay.state / "nowhere")),
        ("rollback-9/dropin.conf", lambda relay: (relay.home / "rollback-9").mkdir()),
    ],
)
def test_prune_removes_nothing_when_it_cannot_look_everywhere(relay, unknown, make):
    make(relay)
    done = relay.run("--prune")
    assert done.returncode == 1 and relay.left() == RELEASES
    assert unknown in done.stdout and "nothing removed" in done.stdout


def test_a_release_that_cannot_be_removed_fails_the_prune(relay):
    (relay.state / "stuck").write_text(OLD[-1], encoding="utf-8")  # the first one that goes
    done = relay.run("--prune")
    assert done.returncode == 1
    assert relay.left() == [OLD[-1], *NEWEST]


def test_an_update_prunes_at_its_end_and_never_fails_because_of_it(relay):
    done = relay.run()
    assert done.returncode == 0, done.stdout + done.stderr
    updated = relay.left()[-1]
    assert relay.left() == [*RELEASES[-2:], updated] and updated.endswith("-pypi-0.9.0")

    (relay.home / "version").write_text("0.6.0\n", encoding="utf-8")
    relay.release(OLD[0])  # two updates in one second share a release, and three need no prune
    (relay.state / "no-unit-paths").touch()
    done = relay.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "nothing removed" in done.stdout and (relay.home / "version").read_text() == "0.9.0\n"


def test_a_release_that_an_update_made_goes_when_it_is_old(relay):
    assert relay.run().returncode == 0
    updated = relay.left()[-1]
    newer = [f"2999010{day}-120000-pypi-9.{day}.0" for day in range(1, 4)]
    for name in newer:
        relay.release(name)
    relay.dropin.write_text(relay.names(newer[-1]), encoding="utf-8")
    done = relay.run("--prune")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"removed release {updated}" in done.stdout
    # The backup that the update left is the rollback, so what ran before it stays.
    assert relay.left() == [RELEASES[-1], *newer]


@pytest.mark.parametrize(("argument", "left"), [([], NEWEST), (["--check"], RELEASES)])
def test_a_run_without_an_update_prunes_too_and_a_check_never_does(relay, argument, left):
    (relay.home / "version").write_text("0.9.0\n", encoding="utf-8")
    done = relay.run(*argument)
    assert done.returncode == 0, done.stdout + done.stderr
    assert relay.left() == left


def test_a_run_without_a_network_fails_as_before_and_prunes(relay):
    (relay.state / "offline").touch()
    done = relay.run()
    assert done.returncode != 0
    assert relay.left() == NEWEST
