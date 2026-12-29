"""#3500: the ways people write versions, percentages, paths, links and ids, and what must stay as it is written."""

import time

import pytest
from kollabor_voice.spoken_form import spoken_form


@pytest.mark.parametrize(
    ("written", "heard"),
    [
        # Percentages: signs, ranges, thousands, and every digit after the point.
        ("It is 12.05% now.", "It is twelve point zero five percent now."),
        ("It fell .5%.", "It fell point five percent."),
        ("It was 0.125%.", "It was zero point one two five percent."),
        ("It changed by -5%.", "It changed by minus five percent."),
        ("It is +3.2% today.", "It is plus three point two percent today."),
        ("Between 10-15% of them.", "Between ten to fifteen percent of them."),
        ("Between 10–15% of them.", "Between ten to fifteen percent of them."),
        ("From 10%-15%.", "From ten percent to fifteen percent."),
        ("Up 1,234%.", "Up one thousand two hundred thirty-four percent."),
        # Versions: a zero is said, the word "version" is enough, and so is what comes after the numbers.
        ("Use v2.05", "Use version two point zero five"),
        ("Use 1.02.3", "Use one point zero two point three"),
        ("Version 2.5 is out", "Version two point five is out"),
        ("Versions 2.4, 2.5 and 3.0 work", "Versions two point four, two point five and three point zero work"),
        (
            "Use v1.2.3-rc.1 now",
            "Use version one point two point three rc one now",
        ),
        ("Use v1.2.3-beta.", "Use version one point two point three beta."),
        ("Use 1.2.3rc1 now", "Use one point two point three rc one now"),
        (
            "From v0.35.0 to v0.36.0",
            "From version zero point thirty-five point zero to version zero point thirty-six point zero",
        ),
        # Paths: home and drive folders, a folder of one name, names with spaces, and paths that go up.
        ("See ../../a/b.ts:42-50.", "See a file."),
        ("Edit $HOME/.kollab/config.json.", "Edit a file."),
        ("Edit ${HOME}/.kollab/config.json.", "Edit a file."),
        (r"Edit %APPDATA%\Kollab\config.json.", "Edit a file."),
        ("Open C:/Users/Ada/cart.py.", "Open a file."),
        (r"Open D:\Projects now", "Open a folder now"),
        (r"Open C:\Program Files (x86)\App\x.exe.", "Open a file."),
        (r"Open \\server\share\a.txt.", "Open a file."),
        ("Look in src/components/ first.", "Look in a folder first."),
        ("Look in src/.", "Look in a folder."),
        ("Run tests/**/*.py", "Run a file"),
        ("Run ~/a.sh, then build src/app/.", "Run a file, then build a folder."),
        ("The Makefile is in /opt/shop/Makefile.", "The Makefile is in a file."),
        ("Edit .env now", "Edit .env now"),
        ("In ~/shop ~/a.py is new", "In a folder a file is new"),
        # Links: any kind, also with parentheses in it.
        ("Join ws://127.0.0.1:7880 now", "Join a link now"),
        ("Clone git@github.com:org/repo.git.", "Clone a link."),
        ("Clone ssh://git@x.com/a.git", "Clone a link"),
        ("Open file:///Users/ada/cart.py.", "Open a link."),
        ("Read [the docs](https://x.com/a_(b)).", "Read the docs."),
        # Commits: several of them, a range, and the long ids of files and images.
        ("The commits 3f2a91c and 4b5c6d7 are in", "The two commits are in"),
        ("I pushed 3f2a91c..4b5c6d7.", "I pushed a commit to a commit."),
        ("Image sha256:" + "3f2a91c0" * 8 + " is up", "Image is up"),
        ("I saved " + "3f2a91c0" * 8, "I saved an ID"),
        # Emoji of the older blocks, flags, and struck-out text that has a path in it.
        ("Wait ⏳ then ⏱️ go ▶️", "Wait then go"),
        ("Info ℹ️ here", "Info here"),
        ("Step 1️⃣ first", "Step one first"),
        ("Flag 🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f here", "Flag here"),
        ("Use ~~`~/a.py`~~ this", "Use this"),
        ("~~~py\nprint(1)\n~~~\nok", "ok"),
    ],
)
def test_heard(written, heard):
    once = spoken_form(written)
    assert once == heard
    assert spoken_form(once) == once  # the engine and the voice service both apply it


@pytest.mark.parametrize(
    "written",
    [
        # Dates, times, money, fractions and phone numbers.
        "Total: $1,240.50 at 5:30 PM on 2026-12-24.",
        "On 24.12.2026 at noon.",
        "On 12.24.2026 at noon.",
        "On 2026.12.24 at noon.",
        "On 12/24/2026 at 12:30:45.",
        "It costs $5.99, €12.50 or £3.",
        "Add 3/4 cup.",
        "Open 24/7.",
        "Call 555-010-0199.",
        "Call +1 (555) 010-0199.",
        "Call 555.010.0199.",
        "Call +1.555.010.0199.",
        # Decimals and words with numbers in them.
        "Python 3.14 takes 2.5 GB and is 1.5x faster.",
        "The 1st x86 chip of the 1990s.",
        "It weighs 12,000 grams.",
    ],
)
def test_stays_as_written(written):
    assert spoken_form(written) == written


def test_a_short_word_with_a_slash_is_no_folder():
    assert spoken_form("Coffee w/ milk") == "Coffee w milk"


@pytest.mark.parametrize(
    "piece",
    ["C:\\a ", "a/", "a b\\", "10-", "1,000,", "v1.", "1.2.3-", "~~a", ".env ", "$a/", "a_(", "[a](b(", "⏳", "~~~\n"],
)
def test_a_very_long_line_takes_no_time(piece):
    began = time.perf_counter()
    spoken_form(piece * 20_000)
    assert time.perf_counter() - began < 30  # under 1 s; a rule that backtracks takes minutes
