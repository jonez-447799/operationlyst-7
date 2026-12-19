"""Client deliverables for the paid 48-hour audit: the 8-tab statutory workbook,
the 2-page A4 CFO/MD brief, and the release-gate checks that verify both.

Everything here is computed from the sanitized Decimal ledger produced by
``run_7_rule_erp_sanitizer``; amounts are rounded to the paisa (ROUND_HALF_UP)
only at presentation time. Sections whose data the client did not supply
(freight, physical count) say so instead of showing invented figures.
"""
from __future__ import annotations

import html
import io
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import polars as pl
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from engine.validation_gate import (
    DEFAULT_PROTECTED_SPARE_SKUS,
    WORKBOOK_8_TABS,
    PokaYokeReleaseGateInput,
    SanitizerReport,
    compute_p1_metrics_decimal,
    normalize_5_col_dataframe,
    run_7_rule_erp_sanitizer,
    strip_owasp_formula_prefix,
    strip_vendor_columns_from_records,
)

ENGINE_VERSION = "operationalyst-python-decimal-v2.2"
PAISE = Decimal("0.01")
GHOST_STOCK_QTY = Decimal("1000000")
REORDER_FREEZE_DAYS = 120
# Lakh/crore grouping for positive amounts (Excel has no native Indian format).
INR_FORMAT = "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00"
HEADER_FILL = PatternFill("solid", fgColor="0F172A")
HEADER_FONT = Font(bold=True, color="F8FAFC")
TITLE_FONT = Font(bold=True, size=14)


def paise(value: Decimal) -> Decimal:
    return Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def inr_text(value: Decimal) -> str:
    """₹ with Indian digit grouping, e.g. ₹1,23,45,678.90."""
    v = paise(value)
    sign = "-" if v < 0 else ""
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}₹{whole}.{frac}"


def as2_bracket(days_idle: int, protected: bool) -> str:
    if protected:
        return "Shielded critical spare"
    if days_idle <= 90:
        return "0-90d Active"
    if days_idle <= 180:
        return "91-180d Slow-moving"
    if days_idle <= 365:
        return "181-365d Non-moving"
    return ">365d Obsolete"


def quarantine_reason(row: dict[str, Any]) -> str:
    sku = (row.get("sku_code") or "").strip()
    qty, cost, moved = row.get("qty_on_hand"), row.get("unit_cost_inr"), row.get("last_movement_date")
    if not sku:
        return "Blank SKU"
    if qty is None:
        return "Quantity missing or unreadable"
    if cost is None:
        return "Unit cost missing or unreadable"
    if moved is None:
        return "Movement date missing or unreadable"
    if cost < 0:
        return "Negative unit cost"
    if qty < 0:
        return "Negative stock"
    if qty > GHOST_STOCK_QTY:
        return "Ghost stock (over 10,00,000 units)"
    return "Failed validation"


@dataclass(frozen=True)
class LineItem:
    sku: str
    name: str
    qty: Decimal
    unit_cost: Decimal
    value: Decimal
    last_movement: date
    days_idle: int
    protected: bool

    @property
    def bracket(self) -> str:
        return as2_bracket(self.days_idle, self.protected)


@dataclass
class AuditPackage:
    plant_name: str
    audit_as_of: date
    report: SanitizerReport
    metrics: dict[str, Decimal]
    items: list[LineItem]
    quarantine: list[dict[str, Any]]
    stripped_pii_columns: list[str]
    rows_in: int
    generated_utc: datetime
    workbook: Workbook = field(repr=False)
    brief_html: str = field(repr=False)
    gates: dict[str, Any]

    @property
    def duplicates_merged(self) -> int:
        """Exact duplicate rows merged by rule R5 (received - valid - quarantined)."""
        return max(self.rows_in - len(self.items) - len(self.quarantine), 0)

    def workbook_bytes(self) -> bytes:
        buf = io.BytesIO()
        self.workbook.save(buf)
        return buf.getvalue()


def _line_items(clean_df: pl.DataFrame, audit_as_of: date) -> list[LineItem]:
    items = []
    for r in clean_df.select(
        ["sku_code", "item_name", "qty_on_hand", "unit_cost_inr", "stock_value_inr", "last_movement_date", "is_protected_spare"]
    ).to_dicts():
        items.append(
            LineItem(
                sku=strip_owasp_formula_prefix(r["sku_code"]),
                name=strip_owasp_formula_prefix(r["item_name"] or ""),
                qty=Decimal(r["qty_on_hand"]),
                unit_cost=Decimal(r["unit_cost_inr"]),
                value=Decimal(r["stock_value_inr"]),
                last_movement=r["last_movement_date"],
                days_idle=(audit_as_of - r["last_movement_date"]).days,
                protected=bool(r["is_protected_spare"]),
            )
        )
    return items


def _header(ws, cells: list[str]) -> None:
    ws.append(cells)
    for c in ws[ws.max_row]:
        c.fill, c.font = HEADER_FILL, HEADER_FONT


def _title(ws, title: str, subtitle: str) -> None:
    ws.append([title])
    ws[ws.max_row][0].font = TITLE_FONT
    ws.append([subtitle])
    ws.append([])


def _money_cols(ws, cols: list[int], first_row: int) -> None:
    for row in ws.iter_rows(min_row=first_row):
        for idx in cols:
            if idx - 1 < len(row) and isinstance(row[idx - 1].value, Decimal):
                row[idx - 1].number_format = INR_FORMAT


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(ord("A") + i)].width = w


def build_workbook(pkg: AuditPackage) -> Workbook:
    m, items, meta_line = pkg.metrics, pkg.items, f"{pkg.plant_name} · stock as of {pkg.audit_as_of.isoformat()}"
    dead = sorted((i for i in items if not i.protected and i.days_idle > 180), key=lambda i: (-i.value, i.sku))
    spares = sorted((i for i in items if i.protected), key=lambda i: (-i.value, i.sku))
    reorder = sorted((i for i in items if not i.protected and i.days_idle > REORDER_FREEZE_DAYS), key=lambda i: (-i.value, i.sku))
    wb = Workbook()
    wb.remove(wb.active)
    t = {name: wb.create_sheet(name) for name in WORKBOOK_8_TABS}

    ws = t["01_Exec_Health"]
    _title(ws, "Executive Health: Inventory & Working Capital", meta_line)
    _header(ws, ["Metric", "Value (INR)", "Basis"])
    for label, value, basis in [
        ("Total book stock value (reconciled)", paise(m["total_book_value_inr"]), "Σ qty × unit cost, all valid rows; ties to ledger to the paisa"),
        ("Dead stock: idle more than 180 days", paise(m["idle_180d_non_spare_inr"]), "Excludes shielded critical spares"),
        ("Slow-moving stock: 91-180 days", paise(m["as2_91_180_inr"]), "AS-2 / Ind AS 2 ageing"),
        ("Annual carrying cost of dead stock (22%)", paise(m["carrying_burn_22_0_inr"]), "11.5% OD interest + 4.5% space + 2.5% insurance + 3.5% scrap"),
        ("   of which OD interest (11.5%)", paise(m["od_interest_11_5_inr"]), ""),
        ("   of which warehouse space (4.5%)", paise(m["warehouse_space_4_5_inr"]), ""),
        ("   of which insurance (2.5%)", paise(m["insurance_2_5_inr"]), ""),
        ("   of which scrap / damage (3.5%)", paise(m["scrap_damage_3_5_inr"]), ""),
        ("Bank drawing-power haircut exposure (75%)", paise(m["bank_dp_haircut_75_inr"]), "75% of dead stock value"),
        ("Shielded critical spares (retain)", paise(m["shielded_spares_inr"]), f"{len(spares)} protected SKUs incl. SP-2210"),
    ]:
        ws.append([label, value, basis])
    ws.append([])
    ws.append(["Rows received", pkg.rows_in, ""])
    ws.append(["Rows valid", len(items), ""])
    ws.append(["Rows quarantined (see 08_Audit_Trail)", len(pkg.quarantine), ""])
    ws.append(["Exact duplicate rows merged", pkg.duplicates_merged, "Identical repeated rows are counted once (rule R5)"])
    _money_cols(ws, [2], 5)
    _widths(ws, [48, 22, 70])

    ws = t["02_Idle_180d_Hitlist"]
    _title(ws, "Idle >180 days: action hitlist", f"{meta_line} · {len(dead)} SKUs · shielded spares excluded")
    _header(ws, ["SKU", "Description", "Qty", "Unit cost (INR)", "Book value (INR)", "Last movement", "Days idle", "AS-2 bracket", "Suggested action"])
    for i in dead:
        action = "Liquidate / return to vendor; NRV write-down review" if i.days_idle > 365 else "Stop reorders; plan consumption or sale"
        ws.append([i.sku, i.name, i.qty, paise(i.unit_cost), paise(i.value), i.last_movement, i.days_idle, i.bracket, action])
    _money_cols(ws, [4, 5], 5)
    _widths(ws, [20, 36, 10, 16, 18, 14, 10, 22, 48])

    ws = t["03_CARO_Bank_DP"]
    _title(ws, "CARO 2020 Clause 3(ii) & Bank Drawing Power", meta_line)
    _header(ws, ["Item", "Value (INR)", "Note"])
    ws.append(["Dead stock (>180 days, ex-spares)", paise(m["idle_180d_non_spare_inr"]), "Stock a lender is likely to exclude from drawing power"])
    ws.append(["Drawing-power haircut exposure (75%)", paise(m["bank_dp_haircut_75_inr"]), "Illustrative 75% margin on ageing stock; confirm with your bank's sanction terms"])
    ws.append([])
    ws.append(["Clause 3(ii)(a): physical vs book variance", "Not assessed", "Needs a physical count file (blind bin count). Not supplied for this engagement."])
    _money_cols(ws, [2], 5)
    _widths(ws, [44, 22, 80])

    ws = t["04_AS2_NRV_Ageing"]
    _title(ws, "AS-2 / Ind AS 2 ageing (NRV review)", meta_line)
    _header(ws, ["Bracket", "SKUs", "Book value (INR)", "% of total"])
    total = sum((i.value for i in items), Decimal("0"))
    for bracket in ["0-90d Active", "91-180d Slow-moving", "181-365d Non-moving", ">365d Obsolete", "Shielded critical spare"]:
        group = [i for i in items if i.bracket == bracket]
        value = sum((i.value for i in group), Decimal("0"))
        pct = paise(value * 100 / total) if total else Decimal("0.00")
        ws.append([bracket, len(group), paise(value), pct])
    ws.append(["Total", len(items), paise(total), Decimal("100.00") if total else Decimal("0.00")])
    _money_cols(ws, [3], 5)
    _widths(ws, [28, 10, 22, 12])

    ws = t["05_Freight_Audit"]
    _title(ws, "Freight rate-card & detention audit (P3)", meta_line)
    ws.append(["Not assessed: no freight, LR or rate-card data was supplied for this engagement."])
    ws.append(["Available as an add-on: share 90 days of LR / freight bills and the contracted rate card."])
    _widths(ws, [100])

    ws = t["06_Spares_Guard"]
    _title(ws, "Critical spares shield: never scrap", f"{meta_line} · SP-2210 + 18 critical CNC/VMC spares")
    _header(ws, ["SKU", "Description", "Qty", "Book value (INR)", "Days idle", "Status"])
    for i in spares:
        ws.append([i.sku, i.name, i.qty, paise(i.value), i.days_idle, "SHIELDED: retain, exclude from disposal"])
    missing = sorted(DEFAULT_PROTECTED_SPARE_SKUS - {i.sku.upper() for i in spares})
    ws.append([])
    ws.append([f"Protected SKUs not present in this stock file: {len(missing)}"])
    _money_cols(ws, [4], 5)
    _widths(ws, [22, 40, 10, 18, 10, 40])

    ws = t["07_Reorder_Cap"]
    _title(ws, "Reorder cap: freeze auto-replenishment", f"{meta_line} · non-spare items idle more than {REORDER_FREEZE_DAYS} days")
    _header(ws, ["SKU", "Description", "Days idle", "Book value (INR)", "Action"])
    for i in reorder:
        ws.append([i.sku, i.name, i.days_idle, paise(i.value), "Freeze open POs / Min-Max / EOQ triggers"])
    _money_cols(ws, [4], 5)
    _widths(ws, [20, 40, 10, 18, 44])

    ws = t["08_Audit_Trail"]
    _title(ws, "Audit trail & provenance", meta_line)
    _header(ws, ["Field", "Value"])
    for k, v in [
        ("Raw input SHA-256", pkg.report.raw_input_sha256),
        ("Clean output SHA-256", pkg.report.clean_output_sha256),
        ("Engine", ENGINE_VERSION),
        ("Rules applied", ", ".join(pkg.report.rules_applied)),
        ("Generated (UTC)", pkg.generated_utc.strftime("%Y-%m-%d %H:%M:%S")),
        ("Rows received / valid / quarantined / duplicates merged", f"{pkg.rows_in} / {len(items)} / {len(pkg.quarantine)} / {pkg.duplicates_merged}"),
        ("Supplier columns removed before processing", ", ".join(pkg.stripped_pii_columns) or "none"),
        ("Client data retention", "Delete the client file and this workbook's source data within 14 days of delivery; record the date below."),
        ("Deletion completed on", ""),
        ("Prepared with", f"Operationalyst {ENGINE_VERSION}"),
        ("Reviewed & signed", "C.JONES SNOWIN, Founder · Snowin Ventures · UDYAM-TN-02-0444630 · 0% GST Bill of Supply"),
    ]:
        ws.append([k, v])
    ws.append([])
    _header(ws, ["Quarantined SKU", "Reason"])
    for q in pkg.quarantine:
        ws.append([strip_owasp_formula_prefix(q.get("sku_code") or "") or "(blank)", quarantine_reason(q)])
    _widths(ws, [44, 110])

    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for c in row:
                if isinstance(c.value, date):
                    c.number_format = "DD-MMM-YYYY"
                c.alignment = Alignment(vertical="top", wrap_text=isinstance(c.value, str) and len(c.value) > 60)
    return wb


def inr_short(value: Decimal) -> str:
    """Headline form: ₹5.15 Cr, ₹40.77 lakh, or the exact amount below ₹1 lakh."""
    v = paise(value)
    if abs(v) >= Decimal("10000000"):
        return f"₹{(v / Decimal('10000000')).quantize(PAISE, rounding=ROUND_HALF_UP)} Cr"
    if abs(v) >= Decimal("100000"):
        return f"₹{(v / Decimal('100000')).quantize(PAISE, rounding=ROUND_HALF_UP)} lakh"
    return inr_text(v)


def share_pct(part: Decimal, whole: Decimal) -> str:
    if whole <= 0:
        return "0.0%"
    return f"{(Decimal(part) * 100 / Decimal(whole)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


AGE_BANDS = ("0-90d Active", "91-180d Slow-moving", "181-365d Non-moving", ">365d Obsolete", "Shielded critical spare")

_BRIEF_CSS = """@page{size:A4;margin:14mm}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{font-family:Arial,Helvetica,sans-serif;color:#0F172A;font-size:10.5pt;margin:0}
.band{background:#0B1320;color:#F8FAFC;padding:12px 16px;border-bottom:4px solid #F59E0B;display:flex;justify-content:space-between;align-items:flex-end}
.brand{font-weight:bold;letter-spacing:3px;font-size:10pt;color:#F59E0B}.bt{font-size:16pt;font-weight:bold;margin-top:2px}
.meta{font-size:9pt;color:#CBD5E1;text-align:right}
.tiles{display:flex;gap:8px;margin:12px 0 4px}.tile{flex:1;border:1px solid #CBD5E1;border-top:4px solid #0F172A;padding:8px 10px}
.tile.hot{border-top-color:#F59E0B}.tl{font-size:8.5pt;color:#475569;text-transform:uppercase;letter-spacing:.5px}
.tv{font-size:15pt;font-weight:bold;margin:3px 0}.ts{font-size:8.5pt;color:#475569}
h2{font-size:12pt;border-bottom:2px solid #F59E0B;padding-bottom:2px;margin:14px 0 6px}
table{border-collapse:collapse;width:100%}td,th{padding:4px 6px;border-bottom:1px solid #CBD5E1;text-align:left}
th{background:#0F172A;color:#F8FAFC;font-weight:bold}.r{text-align:right}.page{page-break-after:always}
.foot{color:#475569;font-size:8.5pt;margin-top:12px}ul,ol{margin:4px 0 4px 18px;padding:0}li{margin:3px 0}"""


def build_cfo_brief_html(pkg: AuditPackage) -> str:
    m = pkg.metrics
    esc = html.escape
    as_of = pkg.audit_as_of.strftime("%d %b %Y")
    top = sorted((i for i in pkg.items if not i.protected and i.days_idle > 180), key=lambda i: (-i.value, i.sku))[:10]
    rows = "".join(
        f"<tr><td>{esc(i.sku)}</td><td>{esc(i.name)}</td><td class=r>{i.days_idle}</td><td class=r>{inr_text(i.value)}</td></tr>" for i in top
    ) or "<tr><td colspan=4>No non-spare item idle more than 180 days.</td></tr>"
    metric = lambda label, key: f"<tr><td>{label}</td><td class=r><b>{inr_text(m[key])}</b></td></tr>"
    book, idle = m["total_book_value_inr"], m["idle_180d_non_spare_inr"]
    tile = lambda label, key, sub, hot=False: (
        f'<div class="tile{" hot" if hot else ""}"><div class="tl">{label}</div>'
        f'<div class="tv">{inr_short(m[key])}</div><div class="ts">{sub}</div></div>'
    )
    bands: dict[str, list[Decimal]] = {b: [Decimal(0), Decimal(0)] for b in AGE_BANDS}
    for item in pkg.items:
        bands[item.bracket][0] += 1
        bands[item.bracket][1] += item.value
    band_rows = "".join(
        f"<tr><td>{b}</td><td class=r>{int(n)}</td><td class=r>{inr_text(v)}</td><td class=r>{share_pct(v, book)}</td></tr>"
        for b, (n, v) in bands.items()
    )
    band = lambda page: (
        f'<div class="band"><div><div class="brand">OPERATIONALYST</div><div class="bt">CFO / MD Brief</div></div>'
        f'<div class="meta">{esc(pkg.plant_name)}<br>stock as of {as_of} · page {page} of 2</div></div>'
    )
    supplier_line = (
        "Supplier details were removed before processing (" + esc(", ".join(pkg.stripped_pii_columns)) + ")."
        if pkg.stripped_pii_columns else "The file contained no supplier names."
    )
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>CFO Brief · {esc(pkg.plant_name)}</title>
<style>{_BRIEF_CSS}</style></head><body>
<div class="page">{band(1)}
<div class="tiles">
{tile("Book stock", "total_book_value_inr", "reconciled to the paisa")}
{tile("Idle over 180 days", "idle_180d_non_spare_inr", share_pct(idle, book) + " of book · spares excluded", True)}
{tile("Carrying cost a year", "carrying_burn_22_0_inr", "22% of idle stock", True)}
{tile("Drawing-power exposure", "bank_dp_haircut_75_inr", "75% of idle stock")}
</div>
<h2>1. Working capital trapped in stock</h2><table>
{metric("Total book stock value (reconciled to the paisa)", "total_book_value_inr")}
{metric("Dead stock: idle more than 180 days (critical spares excluded)", "idle_180d_non_spare_inr")}
{metric("Annual carrying cost of that dead stock (22%)", "carrying_burn_22_0_inr")}
{metric("Bank drawing-power haircut exposure (75%)", "bank_dp_haircut_75_inr")}
{metric("Critical CNC/VMC spares shielded from disposal", "shielded_spares_inr")}
</table><h2>2. Largest idle items</h2><table><tr><th>SKU</th><th>Description</th><th class=r>Days idle</th><th class=r>Book value</th></tr>{rows}</table>
<div class="foot">Full line-level detail: 8-tab workbook (02_Idle_180d_Hitlist).</div></div>
<div>{band(2)}
<h2>3. Stock by age (AS-2 ageing bands)</h2><table><tr><th>Band</th><th class=r>Lines</th><th class=r>Book value</th><th class=r>Share of book</th></tr>{band_rows}</table>
<h2>4. How the figures were produced</h2><ul>
<li>{pkg.rows_in} rows received; {len(pkg.items)} valid; {len(pkg.quarantine)} quarantined with reasons listed in 08_Audit_Trail; {pkg.duplicates_merged} exact duplicate rows merged.</li>
<li>Exact fixed-point Decimal arithmetic; total book value reconciles to the ledger to the paisa.</li>
<li>Dead stock = more than 180 days since last movement. Carrying cost 22% = 11.5% interest + 4.5% space + 2.5% insurance + 3.5% scrap/damage.</li>
<li>{supplier_line}</li></ul>
<h2>5. Critical spares shield</h2><p>SP-2210 and the 18 critical CNC/VMC breakdown spares are kept off every disposal list, so a clean-up drive cannot remove a part that would stop a machine.</p>
<h2>6. Recommended next steps</h2><ol><li>Freeze reorders on items idle more than {REORDER_FREEZE_DAYS} days (07_Reorder_Cap).</li>
<li>Liquidate or return items idle more than 365 days; review NRV write-downs with your auditor.</li>
<li>Share bank sanction terms to confirm drawing-power impact; add freight and physical-count data for the full four-pillar audit.</li></ol>
<div class="foot">Prepared with Operationalyst ({ENGINE_VERSION}). Reviewed &amp; signed: C.JONES SNOWIN, Founder, Snowin Ventures · UDYAM-TN-02-0444630 · 0% GST Bill of Supply.<br>
Input SHA-256 {pkg.report.raw_input_sha256[:16]}… · generated {pkg.generated_utc.strftime('%Y-%m-%d %H:%M UTC')}</div></div></body></html>"""


def build_case_study_html(pkg: AuditPackage, sector: str = "[sector, e.g. CNC machine shop]", region: str = "[region, e.g. Hosur]") -> str:
    """Anonymised one-page case study from this run's real figures.

    Carries no plant name, SKU or supplier. The client quote is left as a
    placeholder: it must be the client's own signed words, never written for them.
    """
    m = pkg.metrics
    book, idle = m["total_book_value_inr"], m["idle_180d_non_spare_inr"]
    idle_lines = sum(1 for i in pkg.items if not i.protected and i.days_idle > 180)
    over_year = sum((i.value for i in pkg.items if not i.protected and i.days_idle > 365), Decimal(0))
    esc = html.escape
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Case study DRAFT</title>
<style>{_BRIEF_CSS}.draft{{background:#F59E0B;color:#0B1320;font-weight:bold;padding:6px 16px;font-size:9.5pt}}
.quote{{border-left:4px solid #F59E0B;padding:8px 12px;margin:10px 0;color:#475569;font-style:italic}}</style></head><body>
<div class="draft">DRAFT: publish only with the client's written permission. Replace every [bracketed] field with facts the client confirms.</div>
<div class="band"><div><div class="brand">OPERATIONALYST CASE STUDY</div><div class="bt">{esc(sector)}, {esc(region)}</div></div>
<div class="meta">48-hour stock audit<br>stock as of {pkg.audit_as_of.strftime('%b %Y')}</div></div>
<div class="tiles">
<div class="tile"><div class="tl">Book stock reviewed</div><div class="tv">{inr_short(book)}</div><div class="ts">{len(pkg.items)} stock lines</div></div>
<div class="tile hot"><div class="tl">Idle over 180 days</div><div class="tv">{inr_short(idle)}</div><div class="ts">{share_pct(idle, book)} of book · {idle_lines} lines</div></div>
<div class="tile hot"><div class="tl">Carrying cost a year</div><div class="tv">{inr_short(m["carrying_burn_22_0_inr"])}</div><div class="ts">at 22% a year</div></div>
<div class="tile"><div class="tl">Critical spares protected</div><div class="tv">{inr_short(m["shielded_spares_inr"])}</div><div class="ts">kept off disposal lists</div></div>
</div>
<h2>The situation</h2><p>[One or two sentences the client agrees with: what they make, their ERP, and why they wanted the audit.]</p>
<h2>What the audit found</h2><ul>
<li>{inr_short(idle)} of stock ({share_pct(idle, book)} of book) had not moved in more than 180 days, costing about {inr_short(m["carrying_burn_22_0_inr"])} a year to hold at 22%.</li>
<li>{inr_short(over_year)} of it had not moved in more than a year.</li>
<li>{len(pkg.quarantine)} of {pkg.rows_in} stock rows had data problems, listed with reasons for the stores team to correct.</li>
<li>Critical breakdown spares worth {inr_short(m["shielded_spares_inr"])} were kept off every disposal list.</li></ul>
<h2>What the client did next</h2><p>[Only actions the client confirms: e.g. reorder freeze, liquidation, NRV review with the auditor.]</p>
<div class="quote">[Client quote: paste the signed words exactly. Never write this for them.]</div>
<div class="foot">Figures from one Operationalyst engine run ({ENGINE_VERSION}), rounded for display. No plant, item or supplier names are shown, and no run fingerprint: the input SHA-256 stays in the internal receipt.</div>
</body></html>"""


def verify_deliverables(pkg: AuditPackage) -> dict[str, Any]:
    """Check what was actually produced, so the release gates are not self-asserted."""
    wb = pkg.workbook
    names_ok = tuple(wb.sheetnames) == WORKBOOK_8_TABS
    protected = {i.sku.upper() for i in pkg.items if i.protected}
    listed = lambda tab: {str(r[0]).upper() for r in wb[tab].iter_rows(min_row=5, values_only=True) if r and r[0]}
    spares_listed = listed("06_Spares_Guard")
    shield_ok = (
        not (protected & listed("02_Idle_180d_Hitlist"))
        and not (protected & listed("07_Reorder_Cap"))
        and protected <= spares_listed
    )
    brief = pkg.brief_html
    brief_ok = brief.count('class="page"') == 1 and "page 2 of 2" in brief and pkg.plant_name in html.unescape(brief)
    return {
        "workbook_sheet_count": len(wb.sheetnames) if names_ok else 0,
        "workbook_tabs_match": names_ok,
        "cfo_brief_present": brief_ok,
        "sp_2210_shield_verified": shield_ok,
    }


def run_full_audit(
    rows: list[dict[str, Any]],
    audit_as_of: date,
    plant_name: str = "Plant 01",
    client_salt: str = "",
) -> AuditPackage:
    """Sanitize, compute, build the workbook and brief, and enforce the G1-G8 release gates."""
    stripped, pii_cols = strip_vendor_columns_from_records(rows, client_salt=client_salt)
    df = pl.DataFrame([{k: "" if v is None else str(v) for k, v in r.items()} for r in stripped])
    report = run_7_rule_erp_sanitizer(normalize_5_col_dataframe(df), audit_as_of=audit_as_of)
    metrics = compute_p1_metrics_decimal(report.clean_df, audit_as_of=audit_as_of)
    now = datetime.now(timezone.utc)
    pkg = AuditPackage(
        plant_name=plant_name.strip() or "Plant 01",
        audit_as_of=audit_as_of,
        report=report,
        metrics=metrics,
        items=_line_items(report.clean_df, audit_as_of),
        quarantine=report.quarantine_df.to_dicts(),
        stripped_pii_columns=pii_cols,
        rows_in=len(rows),
        generated_utc=now,
        workbook=Workbook(),
        brief_html="",
        gates={},
    )
    pkg.workbook = build_workbook(pkg)
    pkg.brief_html = build_cfo_brief_html(pkg)
    checks = verify_deliverables(pkg)
    PokaYokeReleaseGateInput(
        raw_input_sha256=report.raw_input_sha256,
        clean_output_sha256=report.clean_output_sha256,
        workbook_sheet_count=checks["workbook_sheet_count"],
        cfo_brief_present=checks["cfo_brief_present"],
        sp_2210_shield_verified=checks["sp_2210_shield_verified"],
        reconciled_stock_value_inr=report.reconciled_stock_value_inr,
        reported_total_value_inr=metrics["total_book_value_inr"],
        delcert_purge_scheduled_utc=now + timedelta(days=14),
        audit_completed_utc=now,
    )  # raises "Poka-Yoke Release Blocked: ..." if any gate fails
    pkg.gates = {**checks, "all_passed": True}
    return pkg
