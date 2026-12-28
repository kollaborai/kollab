"""Issue #3311: a name may contain two dots; only names that are not one plain folder name are refused."""

import pytest
from fastapi import HTTPException
from kollabor_engine.routes.agents import _agent_name


def test_agent_name_with_two_dots_inside_is_accepted():
    assert _agent_name("release..notes") == "release..notes"


@pytest.mark.parametrize("name", ["", ".", "..", ".. ", "...", "a/b", "../a", "a\\b", "a\0b"])
def test_agent_name_that_could_leave_its_folder_is_refused(name):
    with pytest.raises(HTTPException) as refused:
        _agent_name(name)
    assert refused.value.status_code == 400
