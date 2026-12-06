"""Regression coverage for psutil IPv6 interface netmasks."""

from __future__ import annotations

from types import SimpleNamespace

import kollabor_webui.network_security as network_security
import pytest


@pytest.mark.parametrize(
    "netmask",
    ["ffff:ffff:ffff:ffff::", "ffff:ffff:ffff:ffff::/64", "/64"],
)
def test_ipv6_interface_netmask_is_converted_to_prefixlen(monkeypatch, netmask):
    entry = SimpleNamespace(address="fd12:3456:789a::20", netmask=netmask)
    monkeypatch.setattr(
        network_security.psutil, "net_if_addrs", lambda: {"en0": [entry]}
    )

    networks = network_security.interface_networks_for_hosts([entry.address])

    assert [str(network) for network in networks] == ["fd12:3456:789a::/64"]
    assert network_security.client_in_networks("fd12:3456:789a::40", networks)
    assert not network_security.client_in_networks("fd12:3456:789b::40", networks)


def test_non_contiguous_ipv6_interface_netmask_fails_closed(monkeypatch):
    entry = SimpleNamespace(address="fd12:3456:789a::20", netmask="ffff:ffff:ffff:fffe::")
    monkeypatch.setattr(
        network_security.psutil, "net_if_addrs", lambda: {"en0": [entry]}
    )

    with pytest.raises(ValueError, match="Cannot determine the private subnet"):
        network_security.interface_networks_for_hosts([entry.address])


def test_ipv4_dotted_interface_netmask_still_resolves(monkeypatch):
    entry = SimpleNamespace(address="192.168.1.20", netmask="255.255.255.0")
    monkeypatch.setattr(
        network_security.psutil, "net_if_addrs", lambda: {"en0": [entry]}
    )

    networks = network_security.interface_networks_for_hosts([entry.address])

    assert [str(network) for network in networks] == ["192.168.1.0/24"]
    assert network_security.client_in_networks("192.168.1.40", networks)
