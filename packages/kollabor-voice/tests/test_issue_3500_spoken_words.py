"""#3500: files, links, commits and versions are said the way people talk."""

import pytest
from kollabor_voice.spoken_form import spoken_form


@pytest.mark.parametrize(
    ("written", "heard"),
    [
        # The three lines of the issue, and the one that was right already.
        ("I fixed `~/dev/shop/cart/total.py` and pushed 3f2a91c.", "I fixed a file and pushed a commit."),
        (
            "The report is in ~/Downloads/report.pdf, version 0.36.1.",
            "The report is in a file, version zero point thirty-six point one.",
        ),
        (
            "12 of 14 tests pass, 85%. See https://github.com/sam/shop/pull/42 🎉",
            "twelve of fourteen tests pass, eighty-five percent. See a link",
        ),
        ("Total: $1,240.50 at 5:30 PM on 2026-12-24.", "Total: $1,240.50 at 5:30 PM on 2026-12-24."),
        # A path is a file or a folder, and the sentence keeps its punctuation.
        ("Look in ~/dev/shop, then /usr/local/bin.", "Look in a folder, then a folder."),
        ("It broke in src/cart/total.py:42!", "It broke in a file!"),
        ("See ./build/out/ and ../notes.md", "See a folder and a file"),
        ("The key is in /etc/ssl/.hidden/key.pem?", "The key is in a file?"),
        # These have a slash and are no paths.
        ("TCP/IP and/or a client/server app, 3/4 done", "TCP IP and or a client server app, 3/4 done"),
        ("Type /restart on 12/24/2026", "Type restart on 12/24/2026"),
        # Links.
        ("Open https://a.b/c.", "Open a link."),
        ("Open (https://a.b/c), please", "Open (a link), please"),
        ("It is at www.example.com/a and github.com/sam/shop/pull/42.", "It is at two links."),
        ("Read [the guide](https://a.b/c) on kollabor.ai", "Read the guide on kollabor.ai"),
        # Commits and ids. Plain numbers and words are neither.
        ("Container 3f2a91c4b5d6 stopped", "Container stopped"),
        ("Session 2f1c9a3e-8b7d-4c6e-9f10-1a2b3c4d5e6f is open", "Session is open"),
        ("I saved 2f1c9a3e-8b7d-4c6e-9f10-1a2b3c4d5e6f", "I saved an ID"),
        ("The facade was defaced 5551234 times", "The facade was defaced 5551234 times"),
        # Versions.
        ("Kollab v0.36.1 is out", "Kollab version zero point thirty-six point one is out"),
        ("Use version v2.0.10", "Use version two point zero point ten"),
        ("Python 3.14.7 and v2.5", "Python three point fourteen point seven and version 2.5"),
        # Percent.
        ("100% done, 12.5 % faster", "one hundred percent done, 12.5 percent faster"),
        # Emoji and struck-out text are not said.
        ("✅ Tests pass 👍🏽", "Tests pass"),
        ("It takes ~~two days~~ an hour", "It takes an hour"),
        # A list has a pause between its lines.
        ("Done:\n- Added the test\n- Ran it.\n1. Next\n2. Last", "Done: Added the test, Ran it. Next, Last"),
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
        ("The commit 3f2a91c is live", "The commit is live"),
        ("Commit **3f2a91c** is live", "a commit is live"),
        ("The link https://a.b/c works", "The link works"),
        ("I changed src/a.py, src/b.py and src/c.py", "I changed three files"),
        ("I changed the src/a.py, and src/b.py.", "I changed the two files."),
        ("I saw that a file is gone, give each a file", "I saw that a file is gone, give each a file"),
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
