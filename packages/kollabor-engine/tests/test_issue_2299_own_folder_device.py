"""#2299: another folder of this computer is not a network device in the sidebar.

Every folder on a network has its own device name there. The engine runs all
of this computer's folders, so their agents are the sidebar's local rows. A
folder that joined through this computer keeps its state under
``networks/unjoined/``; the network's ``room`` is what the folders share.
"""

import hashlib
import json

from kollabor_engine.network_aggregate import aggregate_network_snapshot

HOME_FOLDER = "/Users/box"
PROJECT = "/Users/box/dev/proj"
HOME_NET = "0123456789abcdef"
LAB_NET = "fedcba9876543210"


def _record(root, *slugs):
    networks = {slug: {"origin": f"https://{slug}.example", "network_name": f"net-{slug[:4]}"} for slug in slugs}
    (root / "device").mkdir(parents=True)
    (root / "device" / "device.json").write_text(json.dumps({"primary": slugs[0], "networks": networks}))


def _folder(root, workspace, slug, device, *, room, folder_slug=None, **state):
    digest = hashlib.sha256(workspace.encode()).hexdigest()
    path = root / "workspaces" / digest / "networks" / (folder_slug or slug) / "state.json"
    path.parent.mkdir(parents=True)
    state = {"origin": f"https://{slug}.example", "device_name": device, "room": room, **state}
    path.write_text(json.dumps(state))


def _devices(root, network, *rows):
    machine_id = "a" * 32
    (root / "machine-id").write_text(f"{machine_id}\n")
    live = {
        "network": f"net-{network[:4]}",
        "device": "box",
        "remote": [
            {
                "name": name,
                "device": device,
                "handle": f"{name}@{device}",
                "state": "idle",
                "machine_id": identity,
            }
            for name, device, identity in rows
        ],
    }
    blocks = aggregate_network_snapshot(home=root, workspace=HOME_FOLDER, live=live)["networks"]
    block = next(item for item in blocks if item["id"] == network)
    return [row["device"] for row in block["devices"]]


def test_another_folder_of_this_computer_is_not_a_network_device(tmp_path):
    _record(tmp_path, HOME_NET)
    _folder(tmp_path, HOME_FOLDER, HOME_NET, "box", room="home-room", enabled=True)
    _folder(tmp_path, PROJECT, HOME_NET, "box-proj", room="home-room", folder_slug="unjoined", enabled=True)

    assert _devices(
        tmp_path,
        HOME_NET,
        ("koordinator", "box-proj", "a" * 32),
        ("lapis", "server", "b" * 32),
    ) == ["server"]


def test_a_folder_that_turned_its_network_off_hides_nothing(tmp_path):
    _record(tmp_path, HOME_NET)
    _folder(tmp_path, HOME_FOLDER, HOME_NET, "box", room="home-room", enabled=True)
    _folder(tmp_path, PROJECT, HOME_NET, "box-proj", room="home-room", folder_slug="unjoined", enabled=False)

    assert _devices(tmp_path, HOME_NET, ("koordinator", "box-proj", "b" * 32)) == ["box-proj"]


def test_a_name_this_computer_has_on_another_network_hides_nothing(tmp_path):
    # Device names are unique within one network only: on the home network
    # "box-proj" is some other computer.
    _record(tmp_path, HOME_NET, LAB_NET)
    _folder(tmp_path, HOME_FOLDER, HOME_NET, "box", room="home-room", enabled=True)
    _folder(tmp_path, PROJECT, LAB_NET, "box-proj", room="lab-room", folder_slug="unjoined", enabled=True)

    assert _devices(tmp_path, HOME_NET, ("koordinator", "box-proj", "b" * 32)) == ["box-proj"]
