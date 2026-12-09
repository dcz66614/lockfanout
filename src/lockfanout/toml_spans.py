"""Locate conflict arrays in the original TOML bytes."""

import re
import tomllib


_KEY_PART = re.compile(rb'''[A-Za-z0-9_-]+|'[^'\r\n]*'|"(?:[^"\\\r\n]|\\[^\r\n])*"''')
_SPACE = re.compile(rb"[ \t]*")
_TRIVIA = re.compile(rb"(?:[ \t\r\n]+|#[^\n]*)*")
_LINE_END = re.compile(rb"[ \t]*(?:#[^\n]*)?(?:\r?\n|\Z)")
_CONTAINER_EVENT = re.compile(rb"[][{}\"'#]")
_STRING_EVENT = {b'"': re.compile(rb'"+|[\\\r\n]'), b"'": re.compile(rb"'+|[\r\n]")}
_CLOSING = {b"[": b"]", b"{": b"}"}


def _string_end(raw: bytes, start: int) -> int | None:
    quote = raw[start : start + 1]
    multiline = raw.startswith(quote * 3, start)
    pos = start + (3 if multiline else 1)
    while (event := _STRING_EVENT[quote].search(raw, pos)) is not None:
        token = event.group()
        pos = event.end()
        if token.startswith(quote):
            if not multiline:
                return event.start() + 1
            if len(token) >= 3:
                return pos if len(token) <= 5 else None
        elif token == b"\\":
            if not multiline and raw[pos : pos + 1] in (b"\r", b"\n"):
                return None
            pos += 1
        elif not multiline:
            return None
    return None


def _next_line(raw: bytes, start: int) -> int:
    newline = raw.find(b"\n", start)
    return len(raw) if newline == -1 else newline + 1


def _container_end(raw: bytes, start: int) -> int | None:
    closing = [_CLOSING[raw[start : start + 1]]]
    pos = start + 1
    while (event := _CONTAINER_EVENT.search(raw, pos)) is not None:
        token = event.group()
        pos = event.end()
        if token in _CLOSING:
            closing.append(_CLOSING[token])
        elif token in (b"]", b"}"):
            if token != closing.pop():
                return None
            if not closing:
                return pos
        elif token == b"#":
            pos = _next_line(raw, pos)
        else:
            end = _string_end(raw, event.start())
            if end is None:
                return None
            pos = end
    return None


def _is_conflicts_key(key: bytes) -> bool:
    if key[:1] not in _STRING_EVENT:
        return key == b"conflicts"
    try:
        return "conflicts" in tomllib.loads(key.decode("utf-8") + " = 0")
    except ValueError:
        return False


def _conflicts_spans(raw: bytes) -> list[tuple[int, int]] | None:
    spans = []
    pos = 0
    while (pos := _TRIVIA.match(raw, pos).end()) < len(raw):
        if raw[pos : pos + 1] == b"[":
            # A table or array-of-tables header permanently leaves the root table.
            break

        key_start = pos
        while True:
            part = _KEY_PART.match(raw, pos)
            if part is None:
                return None
            pos = _SPACE.match(raw, part.end()).end()
            if raw[pos : pos + 1] != b".":
                break
            pos = _SPACE.match(raw, pos + 1).end()
        if raw[pos : pos + 1] != b"=":
            return None

        start = _SPACE.match(raw, pos + 1).end()
        token = raw[start : start + 1]
        if token in _CLOSING:
            end = _container_end(raw, start)
        elif token in _STRING_EVENT:
            end = _string_end(raw, start)
        elif token in (b"", b"#", b"\r", b"\n"):
            return None
        else:
            pos = _next_line(raw, start)
            continue

        if end is None or (line_end := _LINE_END.match(raw, end)) is None:
            return None
        if token == b"[" and key_start == part.start() and _is_conflicts_key(part.group()):
            spans.append((start, end))
        pos = line_end.end()
    return spans


def find_conflicts_spans(raw_bytes: bytes) -> list[tuple[int, int]]:
    """Return half-open byte spans of root conflicts arrays, or [] on failure."""
    return _conflicts_spans(raw_bytes) or []


def _conflict_group_spans(raw: bytes) -> list[tuple[int, int]] | None:
    """Return the group spans for one uv.lock, or None on a scan failure."""
    arrays = _conflicts_spans(raw)
    if arrays is None or len(arrays) > 1:
        return None
    if not arrays:
        return []

    start, end = arrays[0]
    groups = []
    pos = _TRIVIA.match(raw, start + 1).end()
    while pos < end - 1:
        if raw[pos : pos + 1] != b"[":
            return None
        group_end = _container_end(raw, pos)
        if group_end is None:
            return None
        groups.append((pos, group_end))
        pos = _TRIVIA.match(raw, group_end).end()
        if pos == end - 1:
            break
        if raw[pos : pos + 1] != b",":
            return None
        pos = _TRIVIA.match(raw, pos + 1).end()
    return groups if pos == end - 1 else None
