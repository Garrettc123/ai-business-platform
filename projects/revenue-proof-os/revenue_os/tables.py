"""Reading the exports customers actually send: phone-system call logs, invoice lists, A/R reports.

Lenient where exports are messy (a title row or two above the header, quoted cells, CRLF, a
byte-order mark) and strict where it matters: a column is used only when its heading says what
it holds, and every record keeps the line it came from.
"""
from __future__ import annotations

from .evidence import js_trim
from .offers.lead_review import normalize_header

MAX_BYTES = 10_000_000
MAX_RECORDS = 200_000


def read_csv(text: str) -> list[tuple[int, list[str]]]:
    """Records as (line, trimmed cells). Fully blank records are dropped; the line numbers still
    count them, so line N is line N of the customer's file."""
    if len(text) > MAX_BYTES:
        raise ValueError("That file is over 10 MB. Export a shorter date range.")
    if text.startswith("﻿"):
        text = text[1:]
    out: list[tuple[int, list[str]]] = []
    row: list[str] = []
    cell: list[str] = []
    quoted = False
    line = start = 1
    i, n = 0, len(text)

    def end_record():
        cells = row + [js_trim("".join(cell))]
        if any(cells):
            out.append((start, cells))
            if len(out) > MAX_RECORDS:
                raise ValueError("That file has more than 200,000 rows. Export a shorter date range.")

    while i < n:
        c = text[i]
        if quoted:
            if c == '"' and i + 1 < n and text[i + 1] == '"':
                cell.append('"')
                i += 1
            elif c == '"':
                quoted = False
            else:
                cell.append(c)
                if c == "\n" or (c == "\r" and not (i + 1 < n and text[i + 1] == "\n")):
                    line += 1
        elif c == '"':
            quoted = True
        elif c == ",":
            row.append(js_trim("".join(cell)))
            cell = []
        elif c in "\r\n":
            if c == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            end_record()
            row, cell = [], []
            line += 1
            start = line
        else:
            cell.append(c)
        i += 1
    if quoted:
        raise ValueError("That file has an unclosed quote. Export it again.")
    if cell or row:
        end_record()
    return out


def pick(headers: list[str], aliases: list[str]) -> int | None:
    """The column whose heading is the most preferred alias (aliases are in order of preference)."""
    keys = [normalize_header(h) for h in headers]
    for alias in aliases:
        if alias in keys:
            return keys.index(alias)
    return None


def find_header(records: list[tuple[int, list[str]]], columns: dict[str, list[str]], required,
                scan: int = 15) -> tuple[int, dict[str, int | None]]:
    """The first of the top `scan` records whose headings include what `required(cols)` needs."""
    for index, (_, cells) in enumerate(records[:scan]):
        cols = {k: pick(cells, aliases) for k, aliases in columns.items()}
        if required(cols):
            return index, cols
    raise LookupError


def cell(cells: list[str], index: int | None) -> str:
    return cells[index] if index is not None and index < len(cells) else ""
