"""Make a Markdown text safe to post: no mention, no reference that GitHub would turn into a
notification or a link.

Outside code, GitHub turns ``@name`` (and ``@org/team``) into a mention that notifies the person,
``#123``, ``GH-123`` and ``owner/repo#123`` into links to issues and pull requests, and a
commit hash into a link to a commit. A text written after reading an outside source can hold any
of them, so each is put in a code span (``@name`` -> `` `@name` ``): it is shown as written and
does nothing. The reasoning and what was checked in GitHub's documents are in ``docs/issue.md``.

What is left alone:

* fenced code blocks (the original quotations are there; they are posted unchanged);
* code spans that are already there;
* URLs (``<https://...>`` and bare ``https://...``): a ``#`` or ``@`` in one is part of the link.

What counts as a reference (the safe side: a doubtful case is put in a code span):

* ``@`` followed by a letter or digit, with the e-mail-like text around it kept inside the span
  (``a.b@example.com`` is one span);
* ``#`` followed by digits, ``GH-`` followed by digits (any case), with an optional
  ``owner/repo`` before the ``#``;
* a run of 7 to 40 hexadecimal digits that holds at least one letter and at least one digit (a
  commit hash). A run of digits only is left alone: it is a number far more often than a hash.

Backslash escapes the text already has (``\\_``) are removed inside the span, because a span shows
its content as it is.

A backslash right before a name (``\\@kept``) is dropped when it only escapes the ``@`` or ``#``,
and doubled otherwise, so that it does not escape the backtick that opens the span. A character
reference that is shown as ``@`` or ``#`` (``&#64;``, ``&#x40;``, ``&commat;``, ``&#35;``,
``&#x23;``, ``&num;``) counts as that character, and the span shows the character itself.

A backtick that a backslash escapes (``\\```) is a plain character, not the start of a code span
(GitHub Flavored Markdown spec, "Backslash escapes", example 310: ``\\`not code` `` is not code).
So in ``Ask \\`@kept\\` about it`` the name is outside code and is put in a code span, and the
escaped backticks stay as they are. A backtick with no partner (no closing run of the same
length) is escaped too (``\\```): left bare it could pair with the backticks of a span put round a
name beside it, and the name would end up outside code. Inside a code span a backslash is an
ordinary character (example 348), so it does not hide a closing backtick run. Where a backtick
ends one piece of a line and one starts the next, a space is put between them (``_join``).
"""

from __future__ import annotations

import re

from advisory_runbook.issues import fences

_URL_RE = re.compile(r"<[A-Za-z][A-Za-z0-9+.-]*:[^<>\s]*>|https?://[^\s<>]+")
# A backslash escape, except that of a backtick: that one belongs to the text around, not to a name
_ESCAPED = r"\\[^`]"
_ESC = rf"(?:{_ESCAPED}|[A-Za-z0-9_\-])"
# A character reference that is shown as ``@`` or ``#`` (decimal, hexadecimal with any number of
# leading zeros, and the names). GitHub's pages do not say whether a mention or a link is made
# from what the page shows or from the Markdown text, so these count as ``@`` and ``#`` (the safe
# side; the page shows the same character inside the span).
_AT_REF = r"(?:&#0*64;|&#[xX]0*40;|&commat;)"
_HASH_REF = r"(?:&#0*35;|&#[xX]0*23;|&num;)"
_AT = rf"(?:@|{_AT_REF})"
_HASH = rf"(?:#|{_HASH_REF})"
_HEX_RUN = r"(?<![A-Za-z0-9])[0-9a-fA-F]{7,40}(?![A-Za-z0-9])"
# Every repetition is bounded, so that a long run of letters cannot make the search slow.
_REF_RE = re.compile(
    "|".join(
        [
            # a mention, or an e-mail address (which GitHub does not turn into a mention, but
            # which is kept whole in a span)
            rf"(?:(?:[A-Za-z0-9._%+\-]|{_ESCAPED}){{0,64}}{_AT}{_ESC}{{1,100}}(?:[./]{_ESC}{{1,100}}){{0,4}})",
            # owner/repo#123
            rf"(?<![A-Za-z0-9_])[A-Za-z0-9][A-Za-z0-9_.\-]{{0,100}}/[A-Za-z0-9_.\-]{{1,100}}{_HASH}\d+",
            # #123 and GH-123
            rf"(?<![A-Za-z0-9_&])(?:{_HASH}|(?i:GH-))\d+",
            # a run that may be a commit hash (checked in ``_wrap``)
            _HEX_RUN,
        ]
    )
)
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])")
_AT_REF_RE = re.compile(_AT_REF)
_HASH_REF_RE = re.compile(_HASH_REF)
_BACKTICKS_RE = re.compile(r"`+")
_HEX_ONLY_RE = re.compile(r"[0-9a-fA-F]+")


def _span(text: str) -> str:
    body = _UNESCAPE_RE.sub(r"\1", text)
    # inside a span a character reference is not decoded: write the character the page showed
    body = _HASH_REF_RE.sub("#", _AT_REF_RE.sub("@", body))
    longest = max((len(run) for run in _BACKTICKS_RE.findall(body)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if body.startswith("`") or body.endswith("`") else ""
    return f"{fence}{pad}{body}{pad}{fence}"


def _wrap(match: re.Match[str]) -> str:
    text = match.group(0)
    if _HEX_ONLY_RE.fullmatch(text) and not (
        any(c in "abcdefABCDEF" for c in text) and any(c.isdigit() for c in text)
    ):
        return text  # letters only (a word) or digits only (a number): not taken for a hash
    return _span(text)


def _put_in_spans(text: str) -> str:
    """``text`` (no code span, no URL in it) with every reference in a code span.

    A backslash right before a span would escape its opening backtick and leave the name outside
    code (``\\@kept`` -> ``\\`@kept```). With an odd number of backslashes before a reference:
    one that escapes ``@``, ``#`` or ``&`` is dropped (the page showed the bare character, and
    shows it in the span now); before any other character it is a plain backslash, and is kept by
    doubling it.
    """
    out: list[str] = []
    last = 0
    for match in _REF_RE.finditer(text):
        wrapped = _wrap(match)
        before = text[last : match.start()]
        if wrapped != match.group(0) and before.endswith("\\") and _escaped(text, match.start()):
            before = before[:-1] if match.group(0)[0] in "@#&" else before + "\\"
        out.append(before)
        out.append(wrapped)
        last = match.end()
    out.append(text[last:])
    return "".join(out)


def _neutralize_text(text: str) -> str:
    """A run of text with no code span in it."""
    out: list[str] = []
    pos = 0
    for url in _URL_RE.finditer(text):
        out.append(_put_in_spans(text[pos : url.start()]))
        out.append(url.group(0))
        pos = url.end()
    out.append(_put_in_spans(text[pos:]))
    return "".join(out)


def _escaped(line: str, i: int) -> bool:
    """``line[i]`` has an odd number of backslashes right before it (so it is escaped)."""
    count = 0
    while i - count > 0 and line[i - count - 1] == "\\":
        count += 1
    return count % 2 == 1


def _join(pieces: list[str]) -> str:
    """Join the pieces of a line, with a space where a backtick ends one piece and a backtick
    starts the next. Left together they would be one longer run of backticks and would pair with
    the wrong run: a span put round a name right after a double-backtick span would not be a span,
    and the name would be outside code again."""
    result = ""
    for piece in pieces:
        if (
            piece
            and result.endswith("`")
            and piece.startswith("`")
            and not _escaped(result, len(result) - 1)
        ):
            result += " "
        result += piece
    return result


def _neutralize_line(line: str) -> str:
    """One line outside a fenced block: code spans are kept, the rest is neutralized."""
    out: list[str] = []
    pos = 0
    i = 0
    n = len(line)
    while i < n:
        if line[i] != "`":
            i += 1
            continue
        if _escaped(line, i):  # a plain backtick: it opens nothing
            i += 1
            continue
        j = i
        while j < n and line[j] == "`":
            j += 1
        length = j - i
        # the closing run: the next run of exactly the same length
        k = j
        close = -1
        while k < n:
            if line[k] != "`":
                k += 1
                continue
            m = k
            while m < n and line[m] == "`":
                m += 1
            if m - k == length:
                close = m
                break
            k = m
        if close == -1:
            # No closing run: these backticks are plain characters. They are escaped, so that
            # they cannot join the backticks of a span put round a name next to them (that would
            # pair the wrong runs and leave the name outside code). The page shows the same.
            out.append(_neutralize_text(line[pos:i]))
            out.append("\\`" * length)
            pos = i = j
            continue
        out.append(_neutralize_text(line[pos:i]))
        out.append(line[i:close])
        pos = i = close
    out.append(_neutralize_text(line[pos:]))
    return _join(out)


def neutralize(markdown: str) -> str:
    """``markdown`` with every mention and reference outside code put in a code span."""
    out: list[str] = []
    fence: str | None = None  # the opening run while inside a fenced block
    for line in markdown.split("\n"):
        if fence is None:
            fence = fences.opening(line)
            out.append(line if fence is not None else _neutralize_line(line))
        else:
            out.append(line)
            if fences.closes(line, fence):
                fence = None
    return "\n".join(out)
