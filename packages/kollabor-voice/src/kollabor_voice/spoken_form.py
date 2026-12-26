"""The one text-to-speech boundary: a reply in the form a voice can say.

Stdlib only: the engine and the isolated voice runtime both import it.
"""

from __future__ import annotations

import re

# The bracketed context lines voice_context adds to a voice turn; a model that
# echoes one back must not have it read aloud.
_VOICE_MARKER = re.compile(
    r"\[(?:you already said|you were saying|earlier microphone lines|voice mode on"
    r"|voice instructions)\b[^\]]*\]",
    re.I,
)
_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen"
    " fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
# A number and any digit groups joined to it by spaces, hyphens, parens or a
# plus: one group alone is said as words; a run (a date, a phone number, a
# range) keeps its digits, as do decimals, times, fractions, money, grouped
# 12,000 and tokens like x86, 1st or v2.
_NUMBER_RUN = re.compile(
    r"(?<![\w.,:/$€£#-])(?!0\d)\d+(?:[ ()+-]+\d+)*(?![\w:/%]|[.,]\d)"
)


def _number_words(n: int) -> str:
    """0 <= n < 10**9 in words: 374 -> "three hundred seventy-four"."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return f"{_ONES[hundreds]} hundred" + (
            f" {_number_words(rest)}" if rest else ""
        )
    size, name = (10**6, "million") if n >= 10**6 else (1000, "thousand")
    high, rest = divmod(n, size)
    return f"{_number_words(high)} {name}" + (f" {_number_words(rest)}" if rest else "")


def _spell(match: re.Match[str]) -> str:
    run = match.group()
    # Seven to nine bare digits are an id or a phone number unless round (1000000).
    if not run.isdigit() or len(run) > 9 or (len(run) > 6 and not run.endswith("000")):
        return run
    return _number_words(int(run))


def _group_words(digits: str) -> str:
    """One group of digits: 36 is "thirty-six", 05 is "zero five"."""
    rest = digits.lstrip("0")
    if len(rest) > 9:
        return digits
    zeros = ["zero"] * (len(digits) - len(rest))
    return " ".join([*zeros, _number_words(int(rest))] if rest else zeros)


# 2026-12-24 and 555-010-0199 written with points are no versions.
_DATE_OR_PHONE = re.compile(
    r"\d{1,2}\.\d{1,2}\.(?:19|20)\d\d|(?:19|20)\d\d\.\d{1,2}\.\d{1,2}"
    r"|(?:\d{1,3}\.)?\d{3}\.\d{3}\.\d{4}"
)
_VERSION = re.compile(
    r"(?i)(?<![\w.+])(versions?\s+v?|v)?(\d+(?:\.\d+)+)"
    r"(?:[-+.]?([a-z]{1,9})(?:[-.]?(\d{1,9}))?)?(?!\w|[.,]\d)"  # -beta, -rc.1, rc1, +build5
)


_VERSION_LIST = re.compile(  # version 2.4 → 2.5, versions 2.4, 2.5 and 3.0
    r"(?i)(?<=\bversion |\bversions)\s*v?\d+(?:\.\d+)+"
    r"(?:\s*(?:,\s*and\b|,|and\b|or\b|to\b|→|->|[-–])\s*v?\d+(?:\.\d+)+)+(?!\w|[.,]\d)"
)


def _version_list(match: re.Match[str]) -> str:
    return re.sub(
        r"v?(\d+(?:\.\d+)+)",
        lambda one: " point ".join(map(_group_words, one[1].split("."))),
        match[0],
    )


def _version(match: re.Match[str]) -> str:
    """v0.36.1 -> "version zero point thirty-six point one"."""
    word, numbers, suffix, count = match.groups()
    if not word and (numbers.count(".") < 2 or _DATE_OR_PHONE.fullmatch(numbers)):
        return match[0]  # 2.5 alone is a number
    said = " point ".join(map(_group_words, numbers.split(".")))
    if word:
        said = f"{word.split()[0] if word[1:] else 'version'} {said}"
    return said + f" {suffix or ''} {_group_words(count or '')}".rstrip()


def _reference_words(number: str) -> str:
    """3240 is said "thirty-two forty", 3400 "thirty-four hundred"."""
    if len(number) != 4 or number[1:3] == "00":
        return _number_words(int(number)) if len(number) < 7 else number
    high, low = _number_words(int(number[:2])), int(number[2:])
    return f"{high} {'oh ' if 0 < low < 10 else ''}{_number_words(low) if low else 'hundred'}"


def _references(match: re.Match[str]) -> str:
    """ "issue #3240" and "#7, #8 and #9": a bare one is "number seven"."""
    numbers = re.sub(
        r"\d+", lambda m: _reference_words(m[0]), match[3].replace("#", "")
    )
    return (match[1] or match[2] or "number ") + numbers


_AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+"
_PERCENT_RANGE = re.compile(  # 10-15%, 10%–15%
    rf"(?<![\w.,:/-])({_AMOUNT})(\s?%)?\s?[-–—]\s?(?=(?:{_AMOUNT})\s?%)"
)
_PERCENT = re.compile(rf"(?<![\w.,:/])([-−+]?)({_AMOUNT})\s?%")


def _percent(match: re.Match[str]) -> str:
    """-12.05% -> "minus twelve point zero five percent"."""
    whole, _, rest = match[2].replace(",", "").partition(".")
    sign = {"-": "minus ", "−": "minus ", "+": "plus "}.get(match[1], "")
    if len(rest) > 2:  # a long tail is said digit by digit
        rest_words = " ".join(_ONES[int(digit)] for digit in rest)
    else:
        rest_words = _group_words(rest)
    said = [_group_words(whole), f"point {rest_words}" if rest else ""]
    return f"{sign}{' '.join(filter(None, said))} percent"


# What nobody says out loud becomes a noun: "a file", "the commit", "three links".
# _A marks one that still needs its article; _with_articles knows the words around it.
_A = "\ue000"
_NOUNS = "file|folder|link|commit|ID"
# /cart, /a.py, /.env, /*, /..; no full stop
_SEGMENT = r"/(?:\.{2,3}(?![\w.])|\.?[\w@+*-]+(?:\.[\w@+*-]+)*)"
_WINDOWS_SEGMENT = r"\.?[\w@+-]+(?:\.[\w@+-]+)*"
_PATH = re.compile(
    rf"(?<![\w/.~@+-])(?:(?:[A-Za-z]:|%\w+%|\\\\{_WINDOWS_SEGMENT})\\"  # C:\, %APPDATA%\, \\server\
    rf"(?:[^\\\n:*?\"<>|]{{1,60}}\\){{0,40}}{_WINDOWS_SEGMENT}\\?"  # Program Files\a.exe
    rf"|(?:~|@|\.{{1,2}}|\$\w+|\$\{{\w+\}}|[A-Za-z]:)(?:{_SEGMENT})+"  # ~/a, ../a, $HOME/a, C:/a
    rf"|(?:{_SEGMENT}){{2,}}"  # /a/b
    rf"|[\w@+-][\w.@+-]*(?:{_SEGMENT})*/[\w@+*-][\w.@+*-]*\.[A-Za-z]\w{{0,7}}\b"  # a/b.py
    r"|(?:[A-Za-z_.][\w.@+-]+/)(?:[\w.@+-]+/)*(?![\w*]))"  # src/, src/a/; not w/
    r"/?(?::\d+(?:[:-]\d+)?)?"  # :42, :42-50
)
_LINK = re.compile(
    r"(?:\b[A-Za-z][\w+.-]{0,19}://|\bgit@[\w.-]+:|www\."
    r"|(?<![\w@./-])(?:[\w-]+\.)+(?:com|org|net|io|ai|dev|app)/)"
    r"\S*?(?=[.,;:!?)\]}\"'*_`~]*(?:\s|$))"
)
_REFERENCES = re.compile(
    r"(?i)(?:(\b(?:issues?|prs?|requests?|tickets?|bugs?|number)\s+)(?=#?[1-9])|(\b(?:the|this|our|your|my)\s+)(?=#[1-9])|(?<![\w#])(?=#[1-9]))"
    r"(#?\d+(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)#\d+)*)\b(?![.,]\d|\s?%)"
)
_ID = re.compile(  # a UUID, or the digest of a file or an image
    r"\b(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|(?:sha\d+:)?[0-9a-f]{41,128})\b",
    re.I,
)
_COMMIT = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b")


def _path(match: re.Match[str]) -> str:
    last = re.sub(r":[\d:-]+$", "", match[0]).rstrip("/\\").rsplit("/", 1)[-1]
    last = last.rsplit("\\", 1)[-1]
    a_file = re.search(
        r"[\w*]\.[A-Za-z]\w{0,7}$|^\.(?:env|git(?:ignore|config)|\w+rc)$"
        r"|^(?:Makefile|Dockerfile|LICENSE|README|CODEOWNERS|hosts)$",
        last,
    )
    return _A + ("file" if a_file else "folder")


_STEPS = (
    # Code blocks are never said.
    (re.compile(r"```.*?(?:```|\Z)|^~~~.*?(?:^~~~|\Z)", re.S | re.M), " "),
    (re.compile(r"`([^`\n]*)`"), r"\1"),  # inline code keeps its words
    (re.compile(r"~~(?!\s)(?:[^~]|~(?!~))+?(?<!\s)~~"), " "),  # struck out: not said
    (re.compile(r"</?[A-Za-z_][\w:-]*(?:\s[^<>]*)?/?>"), " "),  # field tags, html
    (
        re.compile(r"!?\[([^\]]*)\]\([^()]*(?:\([^()]*\)[^()]*)*\)"),
        r"\1",
    ),  # a link keeps its words
    (_LINK, f"{_A}link"),
    (_PATH, _path),
    (
        re.compile(r"((?<![\w-])[\w-]+\.[A-Za-z]\w{0,7}):\d+(?:[:-]\d+)?\b"),
        r"\1",
    ),  # README.md:42
    (re.compile(r"(?<!\S):(?=\d+\b)|(?<=[(`]):(?=\d+\b)"), "line "),  # :42 alone
    (_ID, f"{_A}ID"),
    (re.compile(r"(?<=\b[0-9a-f]{7})\.{2,3}(?=[0-9a-f]{7})"), " to "),  # a..b
    (_COMMIT, f"{_A}commit"),
    (_VERSION_LIST, _version_list),
    (_VERSION, _version),
    (_PERCENT_RANGE, r"\1\2 to "),
    (_PERCENT, _percent),
    (_REFERENCES, _references),
    (re.compile(r"\\([^\w\s])"), r"\1"),  # markdown escapes: \. \- \( \*
    (re.compile(r"\\"), " "),
    # The lines of a list have a pause between them.
    (re.compile(r"(?<=[^\s.,!?;:])[ \t]*\n\s*(?:[-+*]|\d+[.)])\s+"), ", "),
    (re.compile(r"^[ \t]*(?:#{1,6}\s+|>\s*|[-+*]\s+|\d+[.)]\s+)", re.M), ""),
    (re.compile(r"(?<=[\w.)])\s*(?:→|⟶|⇒|->|=>)\s*(?=[\w(])"), " to "),
    (re.compile(r"(?<=[\w.)])\s*(?:←|<-)\s*(?=[\w(])"), " from "),
    (re.compile(r"(?<=\w)\s*&\s*(?=\w)"), " and "),
    (re.compile(r"(?<!\d)/|/(?!\d)"), " "),  # 3/4 stays a fraction
    (re.compile(r"\s--?\s+|—|–"), ", "),
    (re.compile(r"(?<!\w)--(?=\w)"), ""),  # --flag
    (re.compile(r"\s=\s"), " equals "),
    (re.compile(r"(?:->|=>|<-|[*_`#~|<>^=\[\]{}→⟶⇒←])+"), " "),
    (re.compile(r"(?<=[0-9])\ufe0f?\u20e3"), " "),  # the frame of a number emoji
    (_NUMBER_RUN, _spell),
    # What LiveKit's filter_emoji drops, and what it leaves: the clocks and buttons, any other
    # sign that asks to be drawn as an emoji (U+FE0F), and the letters inside a flag.
    (
        re.compile(
            "(?:[^\\s0-9#*]\ufe0f|[\U0001f000-\U0001fbff]|[\U000e0020-\U000e007f]"
            "|[\u2600-\u27bf\u2b00-\u2bff\u231a\u231b\u23e9-\u23fa\ufe00-\ufe0f\u200d\u20e3])+"
        ),
        " ",
    ),
)
# "the file <path>" and "<path> file" name it already; so does "container <id>".
_NAMED = re.compile(
    rf"(?<!{_A})\b(?:(?P<article>the|a|an|this|that|my|your|our)\s+)?"
    rf"(?P<noun>file|folder|directory|link|commit|container|image|session|job|run|build|head)"
    rf"\s+{_A}(?P<thing>{_NOUNS})\b",
    re.I,
)
_SEVERAL = re.compile(
    rf"(?:(?<!{_A})\b(?i:{_NOUNS})s\s+)?"  # "the commits a and b" are "the two commits"
    rf"{_A}({_NOUNS})(?:(?:\s*,\s*and\s+|\s*,\s*|\s+and\s+){_A}\1\b)+"
)
_DETERMINER = re.compile(
    r"(?<![\w-])(the|a|an|my|your|our|its|their|each|every|another|any|no|new|old|latest|last"
    r"|first|next|previous|same|current|final"
    rf"|(?!(?:it|that|there|here|what|let|he|she)['’])[\w-]+['’]s)\s+{_A}",
    re.I,
)


def _named(match: re.Match[str]) -> str:
    if match["article"]:
        return f"{match['article']} {match['noun']}"
    said = match["noun"].lower()
    if said in {"file", "folder", "directory", "link", "commit"}:
        return _A + said
    # "container <id>" is a container; "run <path>" is something to do with a file.
    return match["noun"] if match["thing"] in {"commit", "ID"} else match[0]


def _with_articles(text: str) -> str:
    text = _NAMED.sub(_named, text)
    text = re.sub(
        rf"{_A}(file|folder|link|commit)\s+(?:\1|directory)\b", rf"{_A}\1", text
    )
    text = _SEVERAL.sub(lambda m: f"{_number_words(m[0].count(_A))} {m[1]}s", text)
    text = _DETERMINER.sub(r"\1 ", text)
    return re.sub(rf"{_A}(?=[aeiouAEIOU])", "an ", text).replace(_A, "a ")


def spoken_form(text: str) -> str:
    """What a TTS engine should receive for `text`; "" when nothing is left to say.

    Strips the voice context markers, tags, code, markdown and emoji, unescapes
    backslashes, says a path, link or commit id as "a file", "a link" or "a
    commit", says arrows, versions, percentages and whole numbers as words,
    drops other symbols, and keeps punctuation on its word so no engine
    reads a stray dot as "period".
    """
    text = _VOICE_MARKER.sub(" ", text)
    for pattern, repl in _STEPS:
        text = pattern.sub(repl, text)
    text = _with_articles(" ".join(text.split()))
    text = re.sub(  # "save it ." -> "save it.", and ".env" keeps its space
        r"\s+([,!?;:)]|\.(?!\w))", r"\1", text
    )
    text = re.sub(r"([.!?;:]),", r"\1", text)  # a list after "**Done:**"
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"^[\s.,!?;:]+", "", text)
    return text if any(ch.isalnum() for ch in text) else ""
