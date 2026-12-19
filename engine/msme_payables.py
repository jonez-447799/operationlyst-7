"""P5: year-end check of payments to micro and small suppliers.

Section 43B(h) of the Income-tax Act, 1961 (section 37(2)(g) of the
Income-tax Act, 2025 from tax year 2026-27) allows a deduction for a sum owed
to a micro or small enterprise only in the year it is actually paid, when it is
paid later than the time limit in section 15 of the MSMED Act, 2006:

* 15 days from the day of acceptance when there is no written agreement;
* the agreed period when there is a written agreement, never more than 45 days.

Medium enterprises and traders are outside these provisions. Payments made
late but within the same tax year do not move the deduction (the supplier may
still claim interest under the MSMED Act).

This module classifies every bill with exact Decimal arithmetic, hashes supplier
names (VND_<16 hex>) before anything is written, and produces a workbook and a
one-page brief. It is a working tool for the client's CA, not tax advice.
"""
from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from engine.deliverables import ENGINE_VERSION, INR_FORMAT, _BRIEF_CSS, inr_short, inr_text, paise
from engine.erp_export import ExportReadResult, table_from_matrix
from engine.validation_gate import (
    parse_indian_erp_date,
    parse_strict_decimal,
    strip_owasp_formula_prefix,
    strip_vendor_identifier,
)

NO_AGREEMENT_DAYS = 15
REDACTED = "[***]"  # no letters, so a short supplier name can never match inside the marker itself
BRIEF_DUE_ROWS = 8  # keeps the brief on one A4 page; the workbook lists every bill
MAX_AGREED_DAYS = 45

PAYABLES_ALIASES: dict[str, tuple[str, ...]] = {  # noqa: RUF012
    "supplier": ("supplier_name", "vendor_name", "party_name", "party_s_name", "party", "supplier", "vendor",
                 "creditor", "creditor_name", "ledger_name", "name_of_supplier"),
    "msme_type": ("msme_type", "msme_category", "msme_status", "msme_classification", "enterprise_type",
                  "type_of_enterprise", "udyam_type", "udyam_category", "msme"),
    "invoice_no": ("invoice_no", "invoice_number", "bill_no", "bill_number", "ref_no", "ref", "reference_no",
                   "voucher_no", "document_no", "inv_no"),
    "invoice_date": ("invoice_date", "bill_date", "inv_date", "voucher_date", "doc_date", "document_date", "date",
                     "posting_date"),
    "acceptance_date": ("acceptance_date", "date_of_acceptance", "accepted_on", "delivery_date", "grn_date",
                        "receipt_date", "goods_receipt_date"),
    "amount": ("invoice_amount", "bill_amount", "amount", "invoice_value", "bill_value", "gross_amount",
               "total_amount"),
    "outstanding": ("pending_amount", "outstanding", "outstanding_amount", "balance_amount", "pending",
                    "due_amount", "unpaid_amount"),
    "paid_amount": ("paid_amount", "amount_paid", "payment_amount", "settled_amount"),
    "payment_date": ("payment_date", "paid_date", "paid_on", "date_of_payment", "settlement_date", "cleared_on"),
    "written_agreement": ("written_agreement", "agreement", "credit_agreement", "has_written_agreement",
                          "agreement_in_writing"),
    "agreed_days": ("agreed_credit_days", "credit_days", "credit_period", "agreed_days", "payment_terms_days",
                    "terms_days", "credit_period_days"),
}

PAYABLES_HEADERS = {a for canon, names in PAYABLES_ALIASES.items() for a in (*names, canon)}

# Status labels, in the order the workbook and brief list them.
PAID_ON_TIME = "Paid on time"
PAID_LATE_SAME_YEAR = "Paid late, same tax year"
PAID_LATE_LATER_YEAR = "Paid late, in a later tax year"
OVERDUE_NOW = "Unpaid, overdue now"
DUE_BEFORE_YEAR_END = "Unpaid, due before year-end"
DUE_AFTER_YEAR_END = "Unpaid, due after year-end"
NOT_COVERED_MEDIUM = "Not covered: medium enterprise"
NOT_COVERED_TRADER = "Not covered: trader"
NOT_COVERED_NON_MSME = "Not covered: not an MSME"
STATUS_UNKNOWN = "MSME status not given: confirm"
STATUSES = (OVERDUE_NOW, DUE_BEFORE_YEAR_END, DUE_AFTER_YEAR_END, PAID_LATE_LATER_YEAR, PAID_LATE_SAME_YEAR,
            PAID_ON_TIME, STATUS_UNKNOWN, NOT_COVERED_MEDIUM, NOT_COVERED_TRADER, NOT_COVERED_NON_MSME)

ACTIONS = {
    OVERDUE_NOW: "Pay now: a late bill is deductible only in the tax year it is paid.",
    DUE_BEFORE_YEAR_END: "Pay by the due date.",
    DUE_AFTER_YEAR_END: "Pay by the due date to keep the deduction in this year.",
    PAID_LATE_LATER_YEAR: "Deduction moves to the year it was paid.",
    PAID_LATE_SAME_YEAR: "No deduction shift; the supplier may claim MSMED Act interest.",
    PAID_ON_TIME: "",
    STATUS_UNKNOWN: "Ask the supplier for their Udyam type and activity.",
    NOT_COVERED_MEDIUM: "",
    NOT_COVERED_TRADER: "",
    NOT_COVERED_NON_MSME: "",
}


def tax_year_end(d: date) -> date:
    """31 March closing the Indian tax year (April to March) that contains d."""
    return date(d.year if d.month <= 3 else d.year + 1, 3, 31)


def _scope(raw: str) -> str | None:
    """None when micro/small; otherwise the 'not covered' or 'unknown' status."""
    v = raw.strip().lower()
    if not v:
        return STATUS_UNKNOWN
    if "trad" in v:
        return NOT_COVERED_TRADER
    if "medium" in v:
        return NOT_COVERED_MEDIUM
    if "micro" in v or "small" in v:
        return None
    if v in {"no", "none", "n", "non msme", "non-msme", "not msme", "not registered", "na", "n/a", "-"}:
        return NOT_COVERED_NON_MSME
    return STATUS_UNKNOWN


def _msme_label(raw: str) -> str:
    """The MSME type as shown in the outputs: a fixed label, never the client's raw text."""
    v = raw.strip().lower()
    scope = _scope(raw)
    if scope == NOT_COVERED_TRADER:
        return "Trader"
    if scope == NOT_COVERED_MEDIUM:
        return "Medium"
    if scope == NOT_COVERED_NON_MSME:
        return "Not MSME"
    if scope is None:
        return "Micro" if "micro" in v else "Small"
    return "Not given" if not v else "Unclear"


def _name_pattern(name: str) -> re.Pattern[str]:
    """A supplier name, matched case-insensitively with any spacing between its words."""
    return re.compile(r"\s*".join(re.escape(ch) for ch in re.sub(r"\s+", "", name)), re.IGNORECASE)


def _clip(text: str, limit: int = 40) -> str:
    """Shorten to `limit` characters without cutting a redaction marker in half."""
    if len(text) <= limit:
        return text
    for m in re.finditer(re.escape(REDACTED), text):
        if m.start() < limit < m.end():
            return text[:m.start()]
    return text[:limit]


def _yes(raw: str) -> bool | None:
    v = raw.strip().lower()
    if v in {"y", "yes", "true", "1", "written", "agreement"}:
        return True
    if v in {"n", "no", "false", "0", ""}:
        return False
    return None


@dataclass(frozen=True)
class BillPortion:
    supplier_id: str
    invoice_no: str
    msme_type: str
    base_date: date
    due_date: date | None
    amount: Decimal
    paid: bool
    payment_date: date | None
    status: str
    note: str = ""
    row: int = 0  # the bill's position in the list read, as in 04_Quarantine


@dataclass
class PayablesPackage:
    plant_name: str
    as_of: date
    year_end: date
    portions: list[BillPortion]
    quarantine: list[dict[str, str]]
    rows_in: int
    notes: list[str]
    generated_utc: datetime
    totals: dict[str, Decimal] = field(default_factory=dict)
    gates: dict[str, Any] = field(default_factory=dict)
    workbook: Workbook | None = field(default=None, repr=False)
    brief_html: str = field(default="", repr=False)

    def workbook_bytes(self) -> bytes:
        buf = io.BytesIO()
        assert self.workbook is not None
        self.workbook.save(buf)
        return buf.getvalue()

    @property
    def at_risk_at_year_end(self) -> Decimal:
        """Unpaid micro/small amounts of this tax year whose due date falls on or before year-end.

        Judged on the due date, not on today's status. A bill due on 31 March is
        included: if it is still unpaid when 31 March ends, any payment is late
        and its deduction moves to the year of payment.
        """
        return sum(
            (p.amount for p in self.portions
             if not p.paid and p.due_date is not None and p.due_date <= self.year_end
             and tax_year_end(p.base_date) == self.year_end),
            Decimal(0),
        )

    @property
    def carried_from_earlier_years(self) -> Decimal:
        return sum(
            (p.amount for p in self.portions
             if not p.paid and p.status == OVERDUE_NOW and tax_year_end(p.base_date) < self.year_end),
            Decimal(0),
        )


def classify(rows: list[dict[str, str]], as_of: date, year_end: date | None = None,
             client_salt: str = "") -> tuple[list[BillPortion], list[dict[str, str]], list[str], Decimal]:
    year_end = year_end or tax_year_end(as_of)
    portions: list[BillPortion] = []
    quarantine: list[dict[str, str]] = []
    notes: list[str] = []
    source_total = Decimal(0)  # bill amounts of every accepted row, as supplied or rebuilt
    has_agreement_col = any("written_agreement" in r for r in rows)
    # Every supplier's name, longest first, is removed from every invoice number (not only
    # from that supplier's own bills), whatever its length or spacing. A short name may
    # occasionally blank part of an unrelated reference: the safe direction.
    # One pass over each invoice number, so a name is never searched for inside a marker
    # that an earlier name has just written.
    all_names = sorted({(r.get("supplier") or "").strip() for r in rows} - {""}, key=len, reverse=True)
    any_name = re.compile("|".join(_name_pattern(nm).pattern for nm in all_names), re.IGNORECASE) if all_names else None
    if rows and not has_agreement_col:
        notes.append("No written-agreement column: the 15-day limit was applied to every bill.")

    for n, r in enumerate(rows, start=1):
        get = lambda k: (r.get(k) or "").strip()  # noqa: E731
        name = get("supplier")
        supplier_id = strip_vendor_identifier(name, client_salt) if name else ""
        invoice_no = strip_owasp_formula_prefix(get("invoice_no"))
        if any_name is not None:
            invoice_no = any_name.sub(REDACTED, invoice_no)
        invoice_no = _clip(invoice_no)

        def reject(reason: str) -> None:
            quarantine.append({"row": str(n), "supplier_id": supplier_id, "invoice_no": invoice_no, "reason": reason})

        if not name:
            reject("Supplier missing")
            continue
        if get("acceptance_date"):
            base = parse_indian_erp_date(get("acceptance_date"))
            if base is None:
                reject("Acceptance date unreadable")
                continue
        else:
            base = parse_indian_erp_date(get("invoice_date"))
            if base is None:
                reject("Invoice date missing or unreadable")
                continue
        try:
            amount = parse_strict_decimal(get("amount")) if get("amount") else None
            outstanding = parse_strict_decimal(get("outstanding")) if get("outstanding") else None
            paid_amount = parse_strict_decimal(get("paid_amount")) if get("paid_amount") else None
        except (ValueError, InvalidOperation):
            reject("Amount unreadable")
            continue
        if amount is None and outstanding is None:
            reject("Amount missing")
            continue
        if any(v is not None and v < 0 for v in (amount, outstanding, paid_amount)):
            reject("Negative amount (debit note or advance): review by hand")
            continue
        payment_date = parse_indian_erp_date(get("payment_date"))
        if get("payment_date") and payment_date is None:
            reject("Payment date unreadable")
            continue
        if amount is None:  # pending-amount export: the bill is what is paid plus what is pending
            amount = outstanding + (paid_amount or Decimal(0))
        if outstanding is None:
            if paid_amount is None:
                paid_amount = amount if payment_date else Decimal(0)
            outstanding = amount - paid_amount
        if not Decimal(0) <= outstanding <= amount:
            reject("Pending amount is more than the bill amount: review by hand")
            continue
        if paid_amount is not None and paid_amount + outstanding != amount:
            reject("Paid and pending amounts do not add up to the bill amount: review by hand")
            continue
        paid_amount = amount - outstanding
        if paid_amount > 0 and payment_date is None:
            reject("Part or all paid, but no payment date")
            continue

        msme_raw = get("msme_type")
        scope = _scope(msme_raw)
        agreement = _yes(get("written_agreement")) if has_agreement_col else False
        if scope is None and agreement is None:
            reject("Written-agreement value unreadable (use Y or N)")
            continue
        limit = NO_AGREEMENT_DAYS
        note = ""
        if scope is None and agreement:
            days_raw = get("agreed_days")
            if not days_raw.isdigit():
                reject("Written agreement but agreed credit days missing")
                continue
            limit = int(days_raw)
            if limit > MAX_AGREED_DAYS:
                limit = MAX_AGREED_DAYS
                note = f"Agreed {days_raw} days; the law caps it at {MAX_AGREED_DAYS}."
        due = base + timedelta(days=limit) if scope is None else None
        source_total += amount
        common = dict(supplier_id=supplier_id, invoice_no=invoice_no, msme_type=_msme_label(msme_raw),
                      base_date=base, due_date=due, row=n)

        if paid_amount > 0:
            if scope is not None:
                status = scope
            elif payment_date <= due:
                status = PAID_ON_TIME
            elif tax_year_end(payment_date) == tax_year_end(base):
                status = PAID_LATE_SAME_YEAR
            else:
                status = PAID_LATE_LATER_YEAR
            portions.append(BillPortion(**common, amount=paid_amount, paid=True, payment_date=payment_date,
                                        status=status, note=note))
        if outstanding > 0:
            if scope is not None:
                status = scope
            elif due < as_of:
                status = OVERDUE_NOW
            elif due <= year_end:
                status = DUE_BEFORE_YEAR_END
            else:
                status = DUE_AFTER_YEAR_END
            portions.append(BillPortion(**common, amount=outstanding, paid=False, payment_date=None,
                                        status=status, note=note))
    return portions, quarantine, notes, source_total


_HEADER_FILL = PatternFill("solid", fgColor="0F172A")
_HEADER_FONT = Font(bold=True, color="F8FAFC")


def _sheet(wb: Workbook, title: str, heading: str, sub: str, header: list[str], rows: list[list[Any]],
           money_cols: tuple[int, ...] = (), widths: tuple[int, ...] = ()) -> None:
    ws = wb.create_sheet(title)
    ws.append([heading])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([sub])
    ws.append([])
    ws.append(header)
    for c in ws[4]:
        c.fill, c.font, c.alignment = _HEADER_FILL, _HEADER_FONT, Alignment(wrap_text=True)
    for r in rows:
        ws.append([strip_owasp_formula_prefix(v) if isinstance(v, str) else v for v in r])
    for col in money_cols:
        for row in ws.iter_rows(min_row=5, min_col=col, max_col=col):
            row[0].number_format = INR_FORMAT
    for row in ws.iter_rows(min_row=5):
        for c in row:
            if isinstance(c.value, date):
                c.number_format = "DD-MMM-YYYY"
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w


def _build_workbook(pkg: PayablesPackage) -> Workbook:
    wb = Workbook()
    wb.remove(wb.active)
    t = pkg.totals
    summary = [[s, t.get(s, Decimal(0)), ACTIONS[s]] for s in STATUSES]
    summary += [[], ["At risk if still unpaid on " + pkg.year_end.strftime("%d %b %Y"), pkg.at_risk_at_year_end,
                     "Micro/small bills of this tax year that will be past their due date at year-end."],
                ["Overdue bills from earlier tax years", pkg.carried_from_earlier_years,
                 "Already outside their year; deductible in the year they are paid."],
                ["Total of all bills read", t["all"], "Reconciles to the sum of the statuses above."]]
    _sheet(wb, "01_Summary", "Section 43B(h) / 37(2)(g) MSME payables check",
           f"{pkg.plant_name} · as of {pkg.as_of.strftime('%d %b %Y')} · tax year ending {pkg.year_end.strftime('%d %b %Y')}",
           ["Status", "Amount (₹)", "What to do"], summary, money_cols=(2,), widths=(46, 20, 80))
    todo = sorted((p for p in pkg.portions if not p.paid and p.status in (OVERDUE_NOW, DUE_BEFORE_YEAR_END, DUE_AFTER_YEAR_END)),
                  key=lambda p: (p.due_date or date.max, p.supplier_id))
    _sheet(wb, "02_Pay_Before_Year_End", "Unpaid micro and small supplier bills, by due date",
           "Supplier names are replaced by VND_ codes. Row is the bill's position in the list you sent (as in "
           "04_Quarantine), so two bills with the same invoice number can still be told apart.",
           ["Row", "Due date", "Supplier ID", "Invoice", "MSME type", "Accepted / invoiced", "Unpaid (₹)", "Status",
            "Note"],
           [[p.row, p.due_date, p.supplier_id, p.invoice_no, p.msme_type, p.base_date, p.amount, p.status, p.note]
            for p in todo],
           money_cols=(7,), widths=(8, 14, 22, 16, 14, 18, 16, 30, 40))
    _sheet(wb, "03_All_Bills", "Every bill, split into paid and unpaid portions",
           "Row is the bill's position in the list you sent, as in 02_Pay_Before_Year_End and 04_Quarantine.",
           ["Row", "Supplier ID", "Invoice", "MSME type", "Accepted / invoiced", "Due date", "Portion", "Amount (₹)",
            "Paid on", "Status", "Note"],
           [[p.row, p.supplier_id, p.invoice_no, p.msme_type, p.base_date, p.due_date, "Paid" if p.paid else "Unpaid",
             p.amount, p.payment_date, p.status, p.note] for p in pkg.portions],
           money_cols=(8,), widths=(8, 22, 16, 14, 18, 14, 10, 16, 14, 30, 40))
    _sheet(wb, "04_Quarantine", "Rows not classified", "Fix these in the export and re-run.",
           ["Row", "Supplier ID", "Invoice", "Reason"],
           [[q["row"], q["supplier_id"], q["invoice_no"], q["reason"]] for q in pkg.quarantine], widths=(8, 22, 16, 60))
    rules = [
        ["Law", "Section 43B(h), Income-tax Act 1961; section 37(2)(g), Income-tax Act 2025 (from tax year 2026-27); section 15, MSMED Act 2006."],
        ["Time limit", f"{NO_AGREEMENT_DAYS} days from acceptance without a written agreement; the agreed days with one, capped at {MAX_AGREED_DAYS}."],
        ["Start date", "Acceptance or delivery date when given, otherwise the invoice date."],
        ["Covered", "Micro and small enterprises. Medium enterprises and traders are not covered."],
        ["Effect", "A bill paid after its limit is deductible only in the tax year it is paid."],
        ["Inputs", "; ".join(pkg.notes) or "No assumptions needed."],
        ["Engine", f"{ENGINE_VERSION}; exact Decimal arithmetic; generated {pkg.generated_utc.strftime('%Y-%m-%d %H:%M UTC')}."],
        ["Caution", "A working tool for the client's CA. Confirm supplier status and agreements before filing."],
    ]
    _sheet(wb, "05_Rules", "How this check works", "", ["Item", "Detail"], rules, widths=(14, 120))
    return wb


def _build_brief(pkg: PayablesPackage) -> str:
    esc = html.escape
    t = pkg.totals
    ye = pkg.year_end.strftime("%d %b %Y")
    rows = "".join(
        f"<tr><td>{esc(s)}</td><td class=r>{inr_text(t.get(s, Decimal(0)))}</td><td>{esc(ACTIONS[s])}</td></tr>"
        for s in STATUSES if t.get(s, Decimal(0)) > 0
    ) or "<tr><td colspan=3>No bills read.</td></tr>"
    all_due = sorted((p for p in pkg.portions if not p.paid and p.status in (OVERDUE_NOW, DUE_BEFORE_YEAR_END)),
                     key=lambda p: (p.due_date or date.max, -p.amount))
    due = all_due[:BRIEF_DUE_ROWS]
    short = lambda v: v if len(v) <= 24 else v[:23] + "…"  # noqa: E731
    due_rows = "".join(
        f"<tr><td>{p.due_date.strftime('%d %b %Y') if p.due_date else ''}</td><td>{esc(p.supplier_id)}</td>"
        f"<td>{esc(short(p.invoice_no))}</td><td class=r>{inr_text(p.amount)}</td></tr>" for p in due
    ) or "<tr><td colspan=4>Nothing is overdue or due before year-end.</td></tr>"
    if len(all_due) > len(due):
        due_rows += (f"<tr><td colspan=4>+ {len(all_due) - len(due)} more bills, all listed in "
                     f"02_Pay_Before_Year_End.</td></tr>")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>MSME payables brief · {esc(pkg.plant_name)}</title>
<style>{_BRIEF_CSS}body{{font-size:9.5pt}}td,th{{padding:3px 6px}}h2{{margin:10px 0 5px}}</style></head><body>
<div class="band"><div><div class="brand">OPERATIONALYST</div><div class="bt">MSME Payables: Year-end Check</div></div>
<div class="meta">{esc(pkg.plant_name)}<br>as of {pkg.as_of.strftime('%d %b %Y')} · tax year ends {ye}</div></div>
<div class="tiles">
<div class="tile hot"><div class="tl">At risk on {ye}</div><div class="tv">{inr_short(pkg.at_risk_at_year_end)}</div><div class="ts">if these bills are still unpaid</div></div>
<div class="tile hot"><div class="tl">Overdue now</div><div class="tv">{inr_short(t.get(OVERDUE_NOW, Decimal(0)))}</div><div class="ts">micro and small suppliers</div></div>
<div class="tile"><div class="tl">Status not given</div><div class="tv">{inr_short(t.get(STATUS_UNKNOWN, Decimal(0)))}</div><div class="ts">confirm Udyam type</div></div>
<div class="tile"><div class="tl">Bills read</div><div class="tv">{inr_short(t["all"])}</div><div class="ts">{pkg.rows_in} rows · {len(pkg.quarantine)} need fixing</div></div>
</div>
<h2>1. Where the money stands</h2><table><tr><th>Status</th><th class=r>Amount</th><th>What to do</th></tr>{rows}</table>
<h2>2. Pay first (earliest due dates)</h2><table><tr><th>Due date</th><th>Supplier ID</th><th>Invoice</th><th class=r>Unpaid</th></tr>{due_rows}</table>
<h2>3. The rule</h2><p>A sum owed to a micro or small enterprise and paid after the MSMED Act limit (15 days from acceptance, or the agreed term of up to 45 days in writing) is deductible only in the tax year it is paid: Section 43B(h) of the Income-tax Act, 1961, now section 37(2)(g) of the Income-tax Act, 2025. Medium enterprises and traders are not covered.</p>
<div class="foot">Supplier names are replaced by VND_ codes before processing. A working tool for your CA: confirm supplier status and agreements before filing. Prepared with Operationalyst ({ENGINE_VERSION}) · generated {pkg.generated_utc.strftime('%Y-%m-%d %H:%M UTC')}.</div>
</body></html>"""


def run_payables_check(rows: list[dict[str, str]], as_of: date, plant_name: str = "Plant 01",
                       client_salt: str = "", year_end: date | None = None, notes: list[str] | None = None
                       ) -> PayablesPackage:
    year_end = year_end or tax_year_end(as_of)
    portions, quarantine, class_notes, source_total = classify(rows, as_of, year_end, client_salt)
    totals: dict[str, Decimal] = {s: Decimal(0) for s in STATUSES}
    for p in portions:
        totals[p.status] += p.amount
    totals["all"] = sum((p.amount for p in portions), Decimal(0))
    pkg = PayablesPackage(plant_name=plant_name.strip() or "Plant 01", as_of=as_of, year_end=year_end,
                          portions=portions, quarantine=quarantine, rows_in=len(rows),
                          notes=(notes or []) + class_notes, generated_utc=datetime.now(timezone.utc), totals=totals)
    pkg.workbook = _build_workbook(pkg)
    pkg.brief_html = _build_brief(pkg)

    # Release checks: the statuses reconcile to the paisa, and no supplier name reaches the outputs.
    # The statuses add up, and the portions add up to the accepted bills as supplied.
    reconciled = sum((totals[s] for s in STATUSES), Decimal(0)) == totals["all"] == source_total
    # Every client-supplied string that is rendered (plant label, invoice numbers, notes; MSME
    # types are shown as fixed labels) is checked for every supplier name, ignoring case and
    # spacing. Names of 4+ characters match anywhere, even run into other letters; outside
    # invoice numbers, shorter names must stand alone so ordinary words do not trip the check.
    # Invoice numbers have had every supplier name removed, so any name of any length still
    # found inside one is a leak. The redaction marker is ours, not client text: each invoice
    # number is checked piece by piece around it. Fields and pieces are joined with newlines,
    # which a name (whitespace squeezed out) can never span, and a short name's spacing may
    # not cross one either, so nothing is matched across two fields.
    names = {(r.get("supplier") or "").strip() for r in rows} - {""}
    invoices = [p.invoice_no for p in portions] + [q["invoice_no"] for q in quarantine]
    others = [pkg.plant_name] + [p.note for p in portions] + [p.msme_type for p in portions]
    invoice_text = "\n".join(re.sub(r"\s+", "", piece).upper() for inv in invoices for piece in inv.split(REDACTED))
    other_text = "\n".join(re.sub(r"\s+", "", field).upper() for field in others)
    spaced_other = "\n".join(others).upper()

    def leaks(name: str) -> bool:
        compact = re.sub(r"\s+", "", name).upper()
        if compact in invoice_text:
            return True
        if len(compact) >= 4:
            return compact in other_text
        spaced = r"[^\S\n]*".join(re.escape(ch) for ch in compact)
        return re.search(r"(?<![A-Z0-9])" + spaced + r"(?![A-Z0-9])", spaced_other) is not None

    leak_free = not any(leaks(n) for n in names)
    pkg.gates = {"statuses_reconcile": reconciled, "no_supplier_names": leak_free,
                 "all_passed": reconciled and leak_free}
    if not pkg.gates["all_passed"]:
        raise ValueError(f"43B(h) release check failed: {pkg.gates}")
    return pkg


def read_payables(matrix: list[list[str]]) -> ExportReadResult:
    res = table_from_matrix(matrix, PAYABLES_ALIASES, label_fields=("supplier",), min_hits=3,
                            subtotal_empty_fields=("invoice_date", "acceptance_date"))
    if res.rows:
        keys = set(res.rows[0])
        missing = [f for f in ("supplier", "msme_type") if f not in keys]
        if not ({"invoice_date", "acceptance_date"} & keys):
            missing.append("invoice or acceptance date")
        if not ({"amount", "outstanding"} & keys):
            missing.append("amount or pending amount")
        if missing:
            raise ValueError(
                "The payables file is missing: " + ", ".join(missing) + ". It needs supplier, MSME type "
                "(Micro / Small / Medium / Trader / Not MSME), invoice date, amount, and payment date or pending amount."
            )
    return res


def summary_dict(pkg: PayablesPackage) -> dict[str, Any]:
    return {
        "asOf": pkg.as_of.isoformat(),
        "taxYearEnd": pkg.year_end.isoformat(),
        "rows": {"received": pkg.rows_in, "quarantined": len(pkg.quarantine)},
        "inr": {**{s: str(paise(pkg.totals[s])) for s in STATUSES},
                "at_risk_at_year_end": str(paise(pkg.at_risk_at_year_end)),
                "overdue_from_earlier_years": str(paise(pkg.carried_from_earlier_years)),
                "all_bills": str(paise(pkg.totals["all"]))},
        "notes": pkg.notes,
        "releaseChecks": pkg.gates,
    }
