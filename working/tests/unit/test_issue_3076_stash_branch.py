from kollabor.code_service.git import _stash_branch


def test_named_and_unnamed_stash_branches():
    assert _stash_branch("WIP on main: abc subject") == "main"
    assert _stash_branch("On main: test") == "main"
    assert _stash_branch("unrelated subject") == "unknown"
