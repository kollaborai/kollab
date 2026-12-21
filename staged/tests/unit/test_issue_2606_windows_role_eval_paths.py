"""Windows drive paths must not escape role eval projects (#2606)."""

import pytest

from scripts.role_evals import EvalError, relative_path


def test_drive_qualified_path_is_rejected():
    with pytest.raises(EvalError, match="relative path within the project"):
        relative_path("C:/outside/important.txt", "setup file")
