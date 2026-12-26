"""An address as it may be shown: without who signs in there, and without its query.

A password can hold any character, and an address can be cut off or written wrongly. What cannot be told from a
secret is therefore hidden with it.
"""

from __future__ import annotations

import re

HIDDEN = "***"

# Each as it is, or percent-encoded, once or more often.
_AT = re.compile(r"@|%(?:25)*40")
_CUT = re.compile(r"[?#;&=]|%(?:25)*(?:3[BDF]|2[36])", re.IGNORECASE)
_END_OF_HOST = re.compile(r"[/?#]|%(?:25)*(?:2F|3F|23)", re.IGNORECASE)
_HOST = r"(?:[\w.*-]+|\[[0-9A-Fa-f:.]+\])(?::\d{0,5})?"
_HOSTS = re.compile(rf"(?:{_HOST}(?:,{_HOST})*)?")
_IN_TEXT = re.compile(r"\b[a-z][a-z0-9+.-]{0,30}://[^\s\"'`<>]+", re.IGNORECASE)


def fits_header(value: str) -> bool:
    """Whether a header of a request can carry the text, such as a key."""
    return all(" " <= character <= "~" or character == "\t" for character in value)


def shown(address: str) -> str:
    """The address without its user part and its query; its scheme alone when the parts cannot be told apart."""
    scheme, mark, rest = address.partition("://")
    if not mark:  # a password alone, for all that can be told
        return HIDDEN
    start = scheme + mark
    end = _END_OF_HOST.search(rest)
    signs = list(_AT.finditer(rest))
    if signs:
        last = signs[-1]
        beyond = end is not None and last.start() > end.start()
        if last[0] != "@" or (beyond and _CUT.search(rest, 0, last.start())):
            return start + HIDDEN
        start, rest = f"{start}{HIDDEN}@", rest[last.end() :]
        end = _END_OF_HOST.search(rest)
    if not _HOSTS.fullmatch(rest[: end.start()] if end else rest):
        return start.removesuffix("@") if signs else start + HIDDEN
    cut = _CUT.search(rest)
    return start + (rest[: cut.end()] + HIDDEN if cut else rest)


def shown_in(text: str) -> str:
    """A text with each address in it as it may be shown."""
    return _IN_TEXT.sub(_shown_match, text)


def _shown_match(found: re.Match[str]) -> str:
    address = found[0].rstrip(".,:;!)}" if "{" not in found[0] else ".,:;!)")
    return shown(address) + found[0][len(address) :]


def shown_setting(name: str, value: str) -> str:
    """The value of a setting: an address if its name says so, else a text."""
    is_address = name.lower().endswith(("_url", "_dsn")) and value not in ("", "None")
    return shown(value) if is_address else shown_in(value)
