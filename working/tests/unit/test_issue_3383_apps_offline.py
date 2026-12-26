"""Adding a skill without internet says so in plain words (#3383)."""

import urllib.error

import pytest

import kollabor.apps.service as service_module

SKILL = "https://codeload.github.com/example/skills/tar.gz/main"


def test_no_internet_is_named_in_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))

    monkeypatch.setattr(service_module.urllib.request, "urlopen", refuse)

    with pytest.raises(OSError) as caught:
        service_module._download(SKILL)

    assert str(caught.value) == (
        "this computer could not reach GitHub. Check its internet connection and try again."
    )


def test_an_answer_from_github_keeps_its_code(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError(SKILL, 404, "Not Found", None, None)  # type: ignore[arg-type]

    monkeypatch.setattr(service_module.urllib.request, "urlopen", missing)

    with pytest.raises(urllib.error.HTTPError, match="404"):
        service_module._download(SKILL)
