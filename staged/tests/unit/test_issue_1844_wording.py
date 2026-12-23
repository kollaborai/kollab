"""The no-network screens name the folder, not the computer (#1844).

A computer can be on a network while one of its folders is not.
docs/specs/computer-network-membership.md, "What people see".
"""

from plugins.altview import connect_altview
from plugins.hub.connect_guide import NO_NETWORK_LINE


def test_the_no_network_line_names_the_folder():
    assert NO_NETWORK_LINE == "This folder is not on a network yet."


def test_the_code_hint_points_at_a_folder_on_the_network():
    source = connect_altview.__loader__.get_source(connect_altview.__name__)
    assert "no code? run /connect code in a folder already on the network" in source
    assert "on a device already on the network" not in source
