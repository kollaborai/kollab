"""#3500: files, links, commits and versions are said the way people talk."""

import time

import pytest
from kollabor_voice.spoken_form import spoken_form


@pytest.mark.parametrize(
    ("written", "heard"),
    [
        # The three lines of the issue, and the one that was right already.
        (
            "I fixed `~/dev/shop/cart/total.py` and pushed 3f2a91c.",
            "I fixed a file and pushed a commit.",
        ),
        (
            "The report is in ~/Downloads/report.pdf, version 0.36.1.",
            "The report is in a file, version zero point thirty-six point one.",
        ),
        (
            "12 of 14 tests pass, 85%. See https://github.com/sam/shop/pull/42 🎉",
            "twelve of fourteen tests pass, eighty-five percent. See a link",
        ),
        (
            "Total: $1,240.50 at 5:30 PM on 2026-12-24.",
            "Total: $1,240.50 at 5:30 PM on 2026-12-24.",
        ),
        # A path is a file or a folder, and the sentence keeps its punctuation.
        (
            "Look in ~/dev/shop, then /usr/local/bin.",
            "Look in a folder, then a folder.",
        ),
        ("It broke in src/cart/total.py:42!", "It broke in a file!"),
        (r"I changed C:\Users\Ada\shop\cart.py.", "I changed a file."),
        ("See ./build/out/ and ../notes.md", "See a folder and a file"),
        ("The key is in /etc/ssl/.hidden/key.pem?", "The key is in a file?"),
        (
            "Set it in /opt/shop/.env and ~/.zshrc, not in ~/.kollab",
            "Set it in two files, not in a folder",
        ),
        ("All of ~/dev/.../src/*.py and packages/*/tests/a.py", "All of two files"),
        ("README.md:409 and a.py:12-14", "README.md and a.py"),
        ("It is in a.py:4 and `:42`", "It is in a.py and line forty-two"),
        # These have a slash and are no paths.
        (
            "TCP/IP and/or a client/server app, 3/4 done",
            "TCP IP and or a client server app, 3/4 done",
        ),
        ("Type /restart on 12/24/2026", "Type restart on 12/24/2026"),
        # Links.
        ("Open https://a.b/c.", "Open a link."),
        ("Open (https://a.b/c), please", "Open (a link), please"),
        (
            "It is at www.example.com/a and github.com/sam/shop/pull/42.",
            "It is at two links.",
        ),
        (
            "Read [the guide](https://a.b/c) on kollabor.ai",
            "Read the guide on kollabor.ai",
        ),
        # Commits and ids. Plain numbers and words are neither.
        ("Container 3f2a91c4b5d6 stopped at head 3f2a91c", "Container stopped at head"),
        ("Session 2f1c9a3e-8b7d-4c6e-9f10-1a2b3c4d5e6f is open", "Session is open"),
        ("I saved 2f1c9a3e-8b7d-4c6e-9f10-1a2b3c4d5e6f", "I saved an ID"),
        (
            "The facade was defaced 5551234 times",
            "The facade was defaced 5551234 times",
        ),
        # Issue and pull request numbers.
        (
            "Issue #3240 and PR 3499 are open",
            "Issue thirty-two forty and PR thirty-four ninety-nine are open",
        ),
        (
            "#3405, #3400 and #3004",
            "number thirty-four oh five, thirty-four hundred and three thousand four",
        ),
        (
            "PRs #1566, #1570, and #12 wait",
            "PRs fifteen sixty-six, fifteen seventy, and twelve wait",
        ),
        ("The #1180 run is done", "The eleven eighty run is done"),
        ("tracked in #2 and in issue #12", "tracked in number two and in issue twelve"),
        # Versions.
        (
            "Kollab v0.36.1 is out",
            "Kollab version zero point thirty-six point one is out",
        ),
        ("Use version v2.0.10", "Use version two point zero point ten"),
        (
            "Python 3.14.7 and v2.5",
            "Python three point fourteen point seven and version two point five",
        ),
        # Percent.
        (
            "100% done, 12.5 % faster",
            "one hundred percent done, twelve point five percent faster",
        ),
        # Emoji and struck-out text are not said.
        ("✅ Tests pass 👍🏽", "Tests pass"),
        ("It takes ~~two days~~ an hour", "It takes an hour"),
        # A list has a pause between its lines.
        (
            "Done:\n- Added the test\n- Ran it.\n1. Next\n2. Last",
            "Done: Added the test, Ran it. Next, Last",
        ),
        ("**Done on `web`:**\n- One\n- Two", "Done on web: One, Two"),
    ],
)
def test_heard(written, heard):
    assert spoken_form(written) == heard


@pytest.mark.parametrize(
    ("written", "heard"),
    [
        ("Open the ~/dev/shop/a.py now", "Open the file now"),
        ("Open the file ~/dev/shop/a.py now", "Open the file now"),
        ("Open the `src/a.py` file now", "Open the file now"),
        ("In file src/a.py it says no", "In a file it says no"),
        ("I made a new src/a.py", "I made a new file"),
        (
            "Sam's ~/dev/shop is old and it's ~/dev/shop",
            "Sam's folder is old and it's a folder",
        ),
        ("The commit 3f2a91c is live", "The commit is live"),
        ("Commit **3f2a91c** is live", "a commit is live"),
        ("The link https://a.b/c works", "The link works"),
        ("I changed src/a.py, src/b.py and src/c.py", "I changed three files"),
        ("I changed the src/a.py, and src/b.py.", "I changed the two files."),
        (
            "I saw that a file is gone, give each a file",
            "I saw that a file is gone, give each a file",
        ),
    ],
)
def test_the_words_around_it_still_fit(written, heard):
    assert spoken_form(written) == heard


def test_a_second_pass_changes_nothing():
    """The engine and the voice service both apply it."""
    once = spoken_form(
        "I fixed `~/dev/a/b.py`, pushed 3f2a91c, v0.36.1 is 85% done, see https://a.b/c 🎉\n- one\n- two"
    )
    assert spoken_form(once) == once


@pytest.mark.parametrize(
    "piece",
    ["-", "a-", "/a", "~/", "1.", "#1, ", "`", "~~", "www.", "a.b/", "\n- ", "the "],
)
def test_a_very_long_line_takes_no_time(piece):
    began = time.perf_counter()
    spoken_form(piece * 20_000)
    assert (
        time.perf_counter() - began < 30
    )  # under 1 s; a rule that backtracks takes minutes
