"""The App Review computer: when it starts clean, what it may reach, and how its container is closed off (#3303)."""

import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

FOLDER = Path(__file__).resolve().parents[2] / "scripts" / "review_computer"
SPEC = importlib.util.spec_from_file_location(
    "review_computer_issue_3303", FOLDER / "review.py"
)
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)

NOW = 1_000_000.0


def phone(**state):
    row = {"name": "App Review", "linked": True, "connected": False}
    return {**row, "last_seen": NOW - 60, **state}


def refused(times, age=1.0, cause="invitation_not_waiting"):
    return [{"event": "denied", "at": NOW - age, "cause": cause}] * times


@pytest.mark.parametrize(
    ("phones", "events", "reason"),
    [
        pytest.param(
            [phone()],
            refused(4),
            "another phone is waiting",
            id="another phone keeps asking",
        ),
        pytest.param(
            [phone()], refused(3), None, id="too few refusals to be a waiting phone"
        ),
        pytest.param([phone()], refused(4, age=30), None, id="the other phone gave up"),
        pytest.param(
            [phone()],
            refused(4, cause="invalid_name"),
            None,
            id="refused for another reason",
        ),
        pytest.param(
            [phone(connected=True)],
            refused(9),
            None,
            id="never while a phone is connected",
        ),
        pytest.param(
            [phone(last_seen=NOW - review.CLEAN_AFTER - 1)],
            [],
            "used and idle",
            id="used and nobody is there",
        ),
        pytest.param([phone()], [], None, id="the phone may come back soon"),
        pytest.param(
            [phone(last_seen=None)], [], None, id="linked and not connected yet"
        ),
        pytest.param(
            [phone(linked=False, last_seen=None)],
            [],
            None,
            id="never used, so still clean",
        ),
        pytest.param([], [], "the phone was unpaired", id="unpairing ended the link"),
        pytest.param(
            [phone(name="My iPad")],
            [],
            "the phone was unpaired",
            id="only another link is left",
        ),
    ],
)
def test_when_the_computer_starts_clean(phones, events, reason):
    assert review.restart_reason(NOW, phones, events) == reason


@pytest.fixture
def running(monkeypatch, tmp_path):
    """``run`` with a seed on disk, no real computer, and a clock that only ``sleep`` moves."""
    seed, clock = tmp_path / "seed", SimpleNamespace(now=0.0)
    (seed / ".kollab").mkdir(parents=True)
    (seed / "link").write_text("the link", encoding="utf-8")
    monkeypatch.setattr(review, "SEED", seed)
    monkeypatch.setattr(review, "STATE", tmp_path / "home" / ".kollab")
    monkeypatch.setattr(
        review,
        "start_computer",
        lambda: (SimpleNamespace(poll=lambda: None), "session"),
    )
    fake = SimpleNamespace(
        monotonic=lambda: clock.now,
        time=lambda: NOW + clock.now,
        sleep=lambda seconds: setattr(clock, "now", clock.now + seconds),
    )
    monkeypatch.setattr(review, "time", fake)
    return clock


def test_an_unpaired_phone_ends_the_run_at_once(running, monkeypatch, capsys):
    answers = {
        "/phonelink": {"state": "ready", "phones": []},
        "/phonelink/events": {"events": []},
    }
    monkeypatch.setattr(review, "engine", answers.__getitem__)

    review.run()

    assert capsys.readouterr().out.splitlines() == [
        "clean start: the phone was unpaired"
    ]
    assert running.now == 5


def test_an_old_computer_waits_for_its_phone(running, monkeypatch, capsys):
    """A phone links a day after the start, connects five seconds later, and is put away after ten minutes."""
    day, put_away = 86_400, 600

    def phonelink():
        used = running.now - day
        seen = NOW + day + min(used, put_away) if used >= 5 else None
        state = {"linked": used >= 0, "connected": 5 <= used < put_away}
        return {"state": "ready", "phones": [phone(**state, last_seen=seen)]}

    monkeypatch.setattr(
        review,
        "engine",
        lambda path: phonelink() if path == "/phonelink" else {"events": []},
    )

    review.run()

    assert capsys.readouterr().out.splitlines() == ["clean start: used and idle"]
    assert running.now == day + put_away + review.CLEAN_AFTER + 5


def test_a_computer_that_stays_unreachable_starts_clean(running, monkeypatch, capsys):
    def engine(_path):
        raise ConnectionRefusedError

    monkeypatch.setattr(review, "engine", engine)

    review.run()

    assert capsys.readouterr().out.splitlines()[-1] == "clean start: not ready"
    assert running.now == review.UNREADY_LIMIT + 5


def test_it_reaches_only_dns_and_the_relay(monkeypatch):
    calls = []
    addresses = ["203.0.113.7", "203.0.113.5", "203.0.113.7"]
    monkeypatch.setattr(
        review.socket,
        "getaddrinfo",
        lambda *_: [(2, 1, 6, "", (ip, 443)) for ip in addresses],
    )
    monkeypatch.setattr(
        review.subprocess,
        "run",
        lambda command, **options: calls.append((command, options)),
    )

    review.close_network()

    [(command, options)] = calls
    assert command == ["nft", "-f", "-"]
    assert options["check"] is True, "a firewall that does not load must stop the start"
    rules = [line.strip() for line in options["input"].splitlines()]
    assert [rule for rule in rules if rule.endswith("accept")] == [
        'oifname "lo" accept',
        "ct state established,related accept",
        "ip daddr 1.1.1.1 meta l4proto { tcp, udp } th dport 53 accept",
        "ip daddr { 203.0.113.5, 203.0.113.7 } tcp dport 443 accept",
        'iifname "lo" accept',
        "ct state established,related accept",
    ]
    assert [rule for rule in rules if "policy" in rule] == [
        "type filter hook output priority 0; policy drop;",
        "type filter hook input priority 0; policy drop;",
    ]


@pytest.fixture
def order(monkeypatch):
    steps = []
    for step in (
        "close_network",
        "leave_root",
        "seed",
        "run",
        "healthcheck",
        "link",
        "qr",
    ):
        monkeypatch.setattr(review, step, lambda step=step: steps.append(step))
    return steps


@pytest.mark.parametrize("command", ["seed", "run"])
def test_the_network_closes_and_root_is_gone_before_anything_starts(order, command):
    review.main([command])
    assert order == ["close_network", "leave_root", command]


@pytest.mark.parametrize("command", ["healthcheck", "link", "qr"])
def test_the_other_commands_leave_root_too(order, command):
    review.main([command])
    assert order == ["leave_root", command]


def test_nothing_starts_on_an_open_network(order, monkeypatch):
    def open_network():
        raise subprocess.CalledProcessError(1, "nft")

    monkeypatch.setattr(review, "close_network", open_network)

    with pytest.raises(subprocess.CalledProcessError):
        review.main(["run"])
    assert order == []


def test_a_new_seed_never_replaces_the_link_in_the_review_notes(monkeypatch, tmp_path):
    (tmp_path / "link").write_text("the link", encoding="utf-8")
    monkeypatch.setattr(review, "SEED", tmp_path)
    monkeypatch.setattr(
        review, "start_computer", lambda: pytest.fail("the computer started")
    )

    with pytest.raises(SystemExit, match="already holds a computer"):
        review.seed()


def test_it_does_not_run_without_a_seed(monkeypatch, tmp_path):
    monkeypatch.setattr(review, "SEED", tmp_path)
    monkeypatch.setattr(
        review, "start_computer", lambda: pytest.fail("the computer started")
    )

    with pytest.raises(SystemExit, match="Run the seed service first"):
        review.run()


@pytest.mark.parametrize(
    "result",
    [
        {"role": "tool", "content": "+    return round("},
        {"role": "user", "content": "Tool result: [terminal] diff"},
    ],
)
def test_the_agent_runs_a_real_command_and_then_explains_it(result):
    question = {"role": "user", "content": "What is here?"}

    assert "<terminal>git diff</terminal>" in review.answer(
        "/v1", {"messages": [question]}
    )
    explained = review.answer("/v1", {"messages": [question, result]})
    assert "<terminal>" not in explained
    assert "checkout.py" in explained and "come from a script" in explained


def test_both_containers_are_closed_off():
    services = yaml.safe_load((FOLDER / "compose.yml").read_text(encoding="utf-8"))[
        "services"
    ]
    for service in services.values():
        assert (
            not {"ports", "privileged", "network_mode", "devices", "pid"}
            & service.keys()
        )
        assert service["read_only"] is True
        assert service["cap_drop"] == ["ALL"]
        assert set(service["cap_add"]) == {"KILL", "NET_ADMIN", "SETGID", "SETUID"}
        assert service["security_opt"] == ["no-new-privileges:true"]
        assert service["dns"] == [review.DNS]
    assert services["computer"]["volumes"] == [
        "seed:/seed:ro"
    ], "a reviewer must not change the seed"
    assert services["seed"]["volumes"] == ["seed:/seed"]
    assert services["seed"]["profiles"] == [
        "seed"
    ], "a plain `up` must not make a new link"
