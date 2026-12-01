"""Escape, tách và ghép một dòng OAP, giống hệt proto.c phía server (PROTOCOL.md mục 1)."""

from __future__ import annotations

# Response nhiều dòng: OK_<X>|<count>, <count> dòng, rồi END_<X> (PROTOCOL.md mục 2, P6)
MULTI_LINE = {"OK_ROOMS", "OK_ITEMS", "OK_SEARCH", "OK_HISTORY", "OK_ROOM_RESULT"}

MAX_LINE = 4096


def escape(field: str) -> str:
    return field.replace("\\", "\\\\").replace("|", "\\p").replace("\n", "\\n")


def unescape(field: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(field):
        ch = field[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nxt = field[i + 1] if i + 1 < len(field) else ""
        if nxt == "\\":
            out.append("\\")
        elif nxt == "p":
            out.append("|")
        elif nxt == "n":
            out.append("\n")
        else:
            raise ValueError(f"bad escape in {field!r}")
        i += 2
    return "".join(out)


def build(fields: list[str]) -> bytes:
    """Ghép các field thành một dòng, có '\\n' ở cuối."""
    line = "|".join(escape(str(f)) for f in fields) + "\n"
    data = line.encode("utf-8")
    if len(data) > MAX_LINE:
        raise ValueError("line longer than 4096 bytes")
    return data


def parse(line: bytes) -> list[str]:
    """Tách một dòng (đã bỏ '\\n') thành các field đã bỏ escape."""
    text = line.decode("utf-8", errors="replace").rstrip("\r")
    return [unescape(f) for f in text.split("|")]


def is_event(fields: list[str]) -> bool:
    return fields[0].startswith("EVT_")
