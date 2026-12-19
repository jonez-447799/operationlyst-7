"""Read a real ERP stock export (Tally Prime, SAP, Busy, Excel) into row dicts.

Real exports are rarely tidy tables. Tally puts the company name, report title
and period above the column headers, splits "Closing Balance" over Quantity /
Rate / Value (beside Opening, Inwards and Outwards columns with the same names),
ends with a Grand Total row, and identifies stock items by name rather than by
code. This module:

* finds the real header row among the first 40 rows,
* keeps the closing-balance Quantity / Rate when a section row sits above them,
* drops total rows and repeated header rows,
* uses the item name as the item code when the export has no code column
  (Tally stock-item names are unique),
* refuses, with a plain explanation, an export that has no last-movement date.

It only reshapes text; all arithmetic stays in the Decimal engine.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from engine.validation_gate import DEFAULT_PROTECTED_SPARE_SKUS, P1_HEADER_ALIASES, normalize_header_key

_ALIASES: dict[str, str] = {alias: canon for canon, aliases in P1_HEADER_ALIASES.items() for alias in aliases}
for _canon in P1_HEADER_ALIASES:
    _ALIASES.setdefault(_canon, _canon)

HEADER_SCAN_ROWS = 40
MAX_CODE_LEN = 64
_TOTAL_LABELS = {"total", "grand_total", "sub_total", "subtotal", "net_total", "closing_total"}
_CLOSING_CHILD = {
    "quantity": "closing_qty", "qty": "closing_qty",
    "rate": "closing_rate",
    "value": "closing_value", "amount": "closing_value",
}
_SECTION_WORDS = ("opening", "inward", "outward", "receipt", "issue", "consumption", "purchase", "sale", "closing")

MISSING_DATE_HELP = (
    "This export has no last-movement date, so idle days cannot be worked out. "
    "Ask the client for a stock list that includes the date each item last moved "
    "(for example 'Last Voucher Date', 'Last Issue Date', 'Last Movement Date' or SAP 'Posting Date'). "
    "In Tally, a plain Stock Summary does not carry this date; the client's Tally partner can add it "
    "or export it from an ageing or movement report."
)


@dataclass
class ExportReadResult:
    rows: list[dict[str, str]]
    header_row_number: int  # 1-based, as the client sees it in Excel
    notes: list[str] = field(default_factory=list)



def _line_list(lines: list[int], limit: int = 10) -> str:
    """Row numbers for a note: the first `limit`, then how many more."""
    shown = ", ".join(str(n) for n in lines[:limit])
    return shown + (f" and {len(lines) - limit} more" if len(lines) > limit else "")

def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def read_matrix(path: Path, known_headers: set[str] | None = None) -> list[list[str]]:
    """Every row of the first sheet (or the CSV) as text cells.

    known_headers: normalised column names expected in this kind of file; they
    help pick the CSV delimiter. Defaults to the stock-export aliases.
    """
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise ValueError("Old .xls files are not supported: open the file in Excel and save it as .xlsx.")
    if suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        ws = load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [[_cell_text(v) for v in row] for row in ws.iter_rows(values_only=True)]
    text = _decode(path.read_bytes())
    delimiter = _delimiter(text, known_headers if known_headers is not None else set(_ALIASES))
    reader = csv.reader(io.StringIO(text), delimiter=delimiter, quotechar=_quotechar(text, delimiter),
                        skipinitialspace=True)
    return [[c.strip() for c in row] for row in reader]


_CANDIDATES = (",", ";", "\t", "|")


def _delimiter(text: str, known_headers: set[str]) -> str:
    """The delimiter used by the table, ignoring one-cell title rows above it.

    csv.Sniffer fails on files that start with title rows, and counting is fooled
    by Indian amounts such as 1,20,000.00 inside a semicolon file. So, over the
    first 50 non-empty lines, score each candidate first by how many recognised
    column names one line splits into, then by how many lines split into the
    same number of cells (at least 3). Comma wins a full tie.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()][:50]
    best, best_score = ",", (0, 0)
    for candidate in _CANDIDATES:
        widths: dict[int, int] = {}
        header_hits = 0
        for cells in csv.reader(lines, delimiter=candidate, skipinitialspace=True):
            header_hits = max(header_hits, len({normalize_header_key(c) for c in cells} & known_headers))
            if len(cells) >= 3:
                widths[len(cells)] = widths.get(len(cells), 0) + 1
        score = (header_hits, max(widths.values(), default=0))
        if score > best_score:
            best, best_score = candidate, score
    return best


# A number or date wrapped in apostrophes: 'B-1' is not matched, '10', '2.50', '01-04-2025',
# '1,23,456.78' and '01-Apr-2025' are.
_SINGLE_QUOTED_VALUE = re.compile(r"^'(-?[\d.,/: -]+|\d{1,2}[-/ ][A-Za-z]{3}[-/ ]\d{2,4})'$")


def _quotechar(text: str, delimiter: str) -> str:
    """The quote character that splits the table rows most consistently.

    Each candidate (\" first, then ') is tried on the table rows; the one giving
    the most rows of the most common width wins. On a tie, numbers or dates left
    wrapped in apostrophes by the \" reading show a single-quoted export (a number
    is never written with literal apostrophes); otherwise \" wins. So literal
    apostrophes in names stay data, and genuinely single-quoted exports still work.
    """
    table = [ln for ln in text.splitlines() if ln.count(delimiter) >= 2][:50]
    scores: dict[str, int] = {}
    for quote in ('"', "'"):
        widths: dict[int, int] = {}
        for cells in csv.reader(table, delimiter=delimiter, quotechar=quote, skipinitialspace=True):
            widths[len(cells)] = widths.get(len(cells), 0) + 1
        scores[quote] = max(widths.values(), default=0)
    if scores["'"] > scores['"']:
        return "'"
    if scores["'"] == scores['"']:
        cells = (c.strip() for row in csv.reader(table, delimiter=delimiter, quotechar='"', skipinitialspace=True)
                 for c in row)
        if any(_SINGLE_QUOTED_VALUE.match(c) for c in cells):
            return "'"
    return '"'


def _canon(cell: str) -> str | None:
    return _ALIASES.get(normalize_header_key(cell))


def _score(row: list[str]) -> int:
    return len({c for c in map(_canon, row) if c})


def _apply_section_row(headers: list[str], parent: list[str]) -> list[str]:
    """Rename Quantity/Rate/Value under a 'Closing Balance' band; neutralise other bands."""
    out = list(headers)
    carried = ""
    for i, child in enumerate(headers):
        label = parent[i] if i < len(parent) else ""
        if label:
            carried = normalize_header_key(label)
        key = normalize_header_key(child)
        if key in _CLOSING_CHILD and carried and any(w in carried for w in _SECTION_WORDS):
            out[i] = _CLOSING_CHILD[key] if "closing" in carried else f"{carried}_{key}"
    return out


def _apply_inline_sections(headers: list[str]) -> list[str]:
    """'Closing Quantity' -> closing_qty; 'Opening Quantity' stays unmapped."""
    out = list(headers)
    for i, child in enumerate(headers):
        key = normalize_header_key(child)
        if key.startswith("closing_") and key[len("closing_"):] in _CLOSING_CHILD:
            out[i] = _CLOSING_CHILD[key[len("closing_"):]]
    return out


_PROTECTED_TOKEN = re.compile(
    r"(?<![A-Z0-9-])(" + "|".join(sorted((re.escape(c) for c in DEFAULT_PROTECTED_SPARE_SKUS), key=len, reverse=True)) + r")(?![A-Z0-9-])"
)


def _derived_code(name: str) -> str:
    """Code for an export without a code column: a critical-spare code named
    inside the item name (e.g. 'Spindle motor SP-2210') wins, so the spares
    shield still applies (the first one when a name holds several); otherwise
    the name itself."""
    found = [m.group(1) for m in _PROTECTED_TOKEN.finditer(name.upper())]
    if found:  # several codes in one name: it is still a critical spare, keyed on the first
        return found[0]
    if len(name) <= MAX_CODE_LEN:
        return name
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8].upper()
    return f"{name[:MAX_CODE_LEN - 9]}~{digest}"


def rows_from_matrix(matrix: list[list[str]]) -> ExportReadResult:
    if not matrix:
        raise ValueError("The file is empty.")
    scan = matrix[:HEADER_SCAN_ROWS]
    best_idx = max(range(len(scan)), key=lambda i: (_score(scan[i]), -i))
    if _score(scan[best_idx]) < 2:
        raise ValueError(
            "Could not find the column headings in the first 40 rows. The export needs columns for the item "
            "(code or name), closing quantity, rate or unit cost, and the last-movement date."
        )
    notes: list[str] = []
    headers = [h.strip() for h in scan[best_idx]]
    parent = matrix[best_idx - 1] if best_idx > 0 else []
    band_cells = [c for c in parent if c.strip()]
    # A band row (Opening / Inwards / Outwards / Closing) has several cells, or
    # a single "Closing Balance"; a one-cell report title is left alone.
    if len(band_cells) >= 2 or any("closing" in normalize_header_key(c) for c in band_cells):
        sectioned = _apply_section_row(headers, parent)
        if sectioned != headers:
            notes.append("Used the Closing Balance quantity and rate columns.")
        headers = sectioned
    headers = _apply_inline_sections(headers)
    if best_idx:
        notes.append(f"Skipped {best_idx} title row(s) above the column headings.")

    canon_cols: dict[str, int] = {}
    for i, h in enumerate(headers):
        c = _canon(h)
        if c and c not in canon_cols:
            canon_cols[c] = i
    if "last_movement_date" not in canon_cols:
        raise ValueError(MISSING_DATE_HELP)
    if "sku_code" not in canon_cols and "item_name" not in canon_cols:
        raise ValueError("The export has no item code or item name column.")
    code_from_name = "sku_code" not in canon_cols
    name_from_code = "item_name" not in canon_cols
    label_cols = [canon_cols[c] for c in ("sku_code", "item_name") if c in canon_cols]

    rows: list[dict[str, str]] = []
    dropped_lines: list[int] = []
    raw_header = [h.strip() for h in scan[best_idx]]
    for line_no, values in enumerate(matrix[best_idx + 1:], start=best_idx + 2):
        if not any(v.strip() for v in values):
            continue
        if [v.strip() for v in values[: len(raw_header)]] == raw_header:
            continue  # header repeated at a page break
        labels = {normalize_header_key(values[i]) for i in label_cols if i < len(values)}
        date_cell = values[canon_cols["last_movement_date"]] if canon_cols["last_movement_date"] < len(values) else ""
        if labels & _TOTAL_LABELS and not date_cell.strip():
            # A subtotal: total-like label and no movement date. A real item named
            # "Total" that has a date is kept and audited like any other row.
            dropped_lines.append(line_no)
            continue
        rec = {h: (values[i] if i < len(values) else "") for i, h in enumerate(headers) if h}
        if code_from_name:
            name = values[canon_cols["item_name"]].strip() if canon_cols["item_name"] < len(values) else ""
            rec["sku_code"] = _derived_code(name)
        if name_from_code:
            rec["item_name"] = values[canon_cols["sku_code"]].strip() if canon_cols["sku_code"] < len(values) else ""
        rows.append(rec)
    if dropped_lines:
        notes.append(f"Dropped {len(dropped_lines)} total row(s) (total label and no movement date) at "
                     f"row(s) {_line_list(dropped_lines)} of the file. If one is a real item, add its date and re-run.")
    if name_from_code:
        notes.append("No item-name column: used the item code as the description.")
    if code_from_name:
        notes.append("No item-code column: used the stock-item name as the code "
                     "(or the critical-spare code when the name contains one).")
    return ExportReadResult(rows=rows, header_row_number=best_idx + 1, notes=notes)


def load_export(path: Path) -> ExportReadResult:
    return rows_from_matrix(read_matrix(path))


def table_from_matrix(
    matrix: list[list[str]], aliases: dict[str, tuple[str, ...]], label_fields: tuple[str, ...] = (), min_hits: int = 3,
    subtotal_empty_fields: tuple[str, ...] = (),
) -> ExportReadResult:
    """Generic reader for other exports (e.g. a bills-payable list).

    Finds the header row by alias hits, renames columns to the canonical field
    names (first matching column wins), and drops blank, total and repeated
    header rows. Unmapped columns are left out.
    """
    lookup = {a: canon for canon, names in aliases.items() for a in (*names, canon)}
    canon_of = lambda cell: lookup.get(normalize_header_key(cell))  # noqa: E731
    scan = matrix[:HEADER_SCAN_ROWS]
    if not scan:
        raise ValueError("The file is empty.")
    hits = lambda row: len({c for c in map(canon_of, row) if c})  # noqa: E731
    best_idx = max(range(len(scan)), key=lambda i: (hits(scan[i]), -i))
    if hits(scan[best_idx]) < min_hits:
        raise ValueError("Could not find the column headings in the first 40 rows.")
    cols: dict[str, int] = {}
    for i, cell in enumerate(scan[best_idx]):
        c = canon_of(cell)
        if c and c not in cols:
            cols[c] = i
    raw_header = [h.strip() for h in scan[best_idx]]
    rows: list[dict[str, str]] = []
    dropped_lines: list[int] = []
    for line_no, values in enumerate(matrix[best_idx + 1:], start=best_idx + 2):
        if not any(v.strip() for v in values):
            continue
        if [v.strip() for v in values[: len(raw_header)]] == raw_header:
            continue
        labels = {normalize_header_key(values[cols[f]]) for f in label_fields if f in cols and cols[f] < len(values)}
        structural = [values[cols[f]] for f in subtotal_empty_fields if f in cols and cols[f] < len(values)]
        if labels & _TOTAL_LABELS and not any(v.strip() for v in structural):
            dropped_lines.append(line_no)  # a subtotal row: total-like label, structural fields empty
            continue
        rows.append({c: (values[i] if i < len(values) else "") for c, i in cols.items()})
    notes = [f"Skipped {best_idx} title row(s) above the column headings."] if best_idx else []
    if dropped_lines:
        notes.append(f"Dropped {len(dropped_lines)} total row(s) at row(s) {_line_list(dropped_lines)} of the file. "
                     "If one is a real entry, fill in its date and re-run.")
    return ExportReadResult(rows=rows, header_row_number=best_idx + 1, notes=notes)
