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


def _version(match: re.Match[str]) -> str:
    """v0.36.1 -> "version zero point thirty-six point one"."""
    parts = (_number_words(int(p)) if len(p) < 10 else p for p in match[2].split("."))
    return ("version " if match[1] else "") + " point ".join(parts)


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


def _percent(match: re.Match[str]) -> str:
    number = match[1]
    groups = number.split(".")
    spoken = " point ".join(
        _number_words(int(group)) if len(group) < 10 else group for group in groups
    )
    return f"{spoken} percent"


# What nobody says out loud becomes a noun: "a file", "the commit", "three links".
# _A marks one that still needs its article; _with_articles knows the words around it.
_A = "\ue000"
_NOUNS = "file|folder|link|commit|ID"
_SEGMENT = (
    r"/(?:\.{3}|\.?[\w@+*-]+(?:\.[\w@+*-]+)*)"  # /cart, /a.py, /.env, /*; no full stop
)
_WINDOWS_SEGMENT = r"\.?[\w@+-]+(?:\.[\w@+-]+)*"
_PATH = re.compile(
    rf"(?<![\w/.~@+-])(?:[A-Za-z]:\\(?:{_WINDOWS_SEGMENT}\\)+{_WINDOWS_SEGMENT}\\?"  # C:\\Users\\a.py
    rf"|(?:~|\.{{1,2}})(?:{_SEGMENT})+|(?:{_SEGMENT}){{2,}}"  # ~/a, ./a, /a/b
    rf"|[\w@+-][\w.@+-]*(?:{_SEGMENT})*/[\w@+-][\w.@+-]*\.[A-Za-z]\w{{0,7}}\b)"  # a/b.py
    r"/?(?::\d+(?:[:-]\d+)?)?"  # :42, :42-50
)
_LINK = re.compile(
    r"(?:https?://|www\.|(?<![\w@./-])(?:[\w-]+\.)+(?:com|org|net|io|ai|dev|app)/)"
    r"\S*?(?=[.,;:!?)\]}\"'*_`~]*(?:\s|$))"
)
_REFERENCES = re.compile(
    r"(?i)(?:(\b(?:issues?|prs?|requests?|tickets?|bugs?|number)\s+)(?=#?[1-9])|(\b(?:the|this|our|your|my)\s+)(?=#[1-9])|(?<![\w#])(?=#[1-9]))"
    r"(#?\d+(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)#\d+)*)\b(?![.,]\d|\s?%)"
)
_UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
_COMMIT = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b")


def _path(match: re.Match[str]) -> str:
    last = re.sub(r":[\d:-]+$", "", match[0]).rstrip("/\\").rsplit("/", 1)[-1]
    last = last.rsplit("\\", 1)[-1]
    a_file = re.search(
        r"[\w*]\.[A-Za-z]\w{0,7}$|^\.(?:env|git(?:ignore|config)|\w+rc)$", last
    )
    return _A + ("file" if a_file else "folder")


_STEPS = (
    (re.compile(r"```.*?(?:```|$)", re.S), " "),  # code blocks are never said
    (re.compile(r"`([^`\n]*)`"), r"\1"),  # inline code keeps its words
    (re.compile(r"~~(?!\s)[^~]*?(?<!\s)~~"), " "),  # struck out: not said
    (re.compile(r"</?[A-Za-z_][\w:-]*(?:\s[^<>]*)?/?>"), " "),  # field tags, html
    (re.compile(r"!?\[([^\]]*)\]\([^)]*\)"), r"\1"),  # a link keeps its words
    (_LINK, f"{_A}link"),
    (_PATH, _path),
    (
        re.compile(r"((?<![\w-])[\w-]+\.[A-Za-z]\w{0,7}):\d+(?:[:-]\d+)?\b"),
        r"\1",
    ),  # README.md:42
    (re.compile(r"(?<!\S):(?=\d+\b)|(?<=[(`]):(?=\d+\b)"), "line "),  # :42 alone
    (_UUID, f"{_A}ID"),
    (_COMMIT, f"{_A}commit"),
    (
        re.compile(r"(?i)(?<![\w.])((?:version\s+)?v)(\d+\.\d+)(?![\w.]*\d)"),
        _version,
    ),
    (
        re.compile(r"(?i)(?<![\w.])(version\s+v|v)?(\d+(?:\.\d+){2,})(?![\w.]*\d)"),
        _version,
    ),
    (re.compile(r"\bv(?=\d+\.\d)"), "version "),  # v2.5
    (re.compile(r"(?<![\w.,])(\d+(?:\.\d+)?)\s?%"), _percent),
    (_REFERENCES, _references),
    (re.compile(r"\\([^\w\s])"), r"\1"),  # markdown escapes: \. \- \( \*
    (re.compile(r"\\"), " "),
    # The lines of a list have a pause between them.
    (re.compile(r"(?<=[^\s.,!?;:])[ \t]*\n\s*(?:[-+*]|\d+[.)])\s+"), ", "),
    (re.compile(r"^\s*(?:#{1,6}\s+|>\s*|[-+*]\s+|\d+[.)]\s+)", re.M), ""),
    (re.compile(r"(?<=[\w.)])\s*(?:→|⟶|⇒|->|=>)\s*(?=[\w(])"), " to "),
    (re.compile(r"(?<=[\w.)])\s*(?:←|<-)\s*(?=[\w(])"), " from "),
    (re.compile(r"(?<=\w)\s*&\s*(?=\w)"), " and "),
    (re.compile(r"(?<!\d)/|/(?!\d)"), " "),  # 3/4 stays a fraction
    (re.compile(r"\s+--?\s+|—|–"), ", "),
    (re.compile(r"(?<!\w)--(?=\w)"), ""),  # --flag
    (re.compile(r"\s=\s"), " equals "),
    (re.compile(r"(?:->|=>|<-|[*_`#~|<>^=\[\]{}→⟶⇒←])+"), " "),
    (_NUMBER_RUN, _spell),
    # The emoji blocks LiveKit's filter_emoji drops.
    (
        re.compile(
            "[\U0001f000-\U0001fbff\u2600-\u27bf\u2b00-\u2bff\ufe00-\ufe0f\u200d\u20e3]+"
        ),
        " ",
    ),
)
# "the file <path>" and "<path> file" name it already; so does "container <id>".
_NAMED = re.compile(
    rf"\b(?:(?P<article>the|a|an|this|that|my|your|our)\s+)?"
    rf"(?P<noun>file|folder|directory|link|commit|container|image|session|job|run|build|head)"
    rf"\s+{_A}(?:{_NOUNS})\b",
    re.I,
)
_SEVERAL = re.compile(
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
    return (
        _A + said
        if said in {"file", "folder", "directory", "link", "commit"}
        else match["noun"]
    )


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
    text = re.sub(r"\s+([.,!?;:)])", r"\1", text)  # "save it ." -> "save it."
    text = re.sub(r"([.!?;:]),", r"\1", text)  # a list after "**Done:**"
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"^[\s.,!?;:]+", "", text)
    return text if any(ch.isalnum() for ch in text) else ""
