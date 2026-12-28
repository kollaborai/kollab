from types import SimpleNamespace

from plugins.hub.dns.identity import IdentityManager
from plugins.hub.dns.private_directory import PrivateDirectory
from plugins.hub.dns.storage import DNSStorage
from plugins.hub.enrollment_client import _issuer_owner_key


def test_unrelated_corrupt_key_does_not_block_existing_owner(tmp_path):
    keys_dir = tmp_path / "dns" / "keys"
    keys_dir.mkdir(parents=True)
    (keys_dir / "broken.key").write_bytes(b"not a signing key")
    manager = IdentityManager(DNSStorage(tmp_path / "dns"))
    private_hex, public_hex = manager.get_or_create_keypair("first")
    state_dir = tmp_path / "network"
    state_dir.mkdir()
    PrivateDirectory(
        state_dir / "private-directory.json",
        owner_public_key=bytes.fromhex(public_hex),
        workspace_id="workspace",
    )
    client = SimpleNamespace(
        state_dir=state_dir,
        state=SimpleNamespace(workspace_id="workspace"),
    )

    assert _issuer_owner_key(manager, "second", client) == (private_hex, public_hex)
