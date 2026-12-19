"""P5 year-end MSME payables check: Section 43B(h) (1961 Act) / section 37(2)(g) (2025 Act)."""
from datetime import date
from decimal import Decimal

import pytest

from engine.deliver import main as deliver_main
from engine.msme_payables import (
    DUE_AFTER_YEAR_END,
    DUE_BEFORE_YEAR_END,
    NOT_COVERED_MEDIUM,
    NOT_COVERED_TRADER,
    OVERDUE_NOW,
    PAID_LATE_LATER_YEAR,
    PAID_LATE_SAME_YEAR,
    PAID_ON_TIME,
    STATUS_UNKNOWN,
    read_payables,
    run_payables_check,
    tax_year_end,
)
from engine.validation_gate import MsmePayableInvoice, compute_p5_section_43b_h_decimal

AS_OF = date(2026, 12, 19)
HEADER = ["Date", "Ref. No.", "Party's Name", "MSME Type", "Written Agreement", "Credit Days", "Bill Amount",
          "Pending Amount", "Payment Date"]
BILLS = [
    ["10-11-2026", "INV-101", "Supplier A Castings", "Micro", "N", "", "1,20,000.00", "1,20,000.00", ""],
    ["10-12-2026", "INV-102", "Supplier B Tools", "Small", "Y", "30", "2,50,000", "2,50,000", ""],
    ["20-03-2027", "INV-103", "Supplier C Fasteners", "Small", "Y", "60", "80,000", "80,000", ""],
    ["01-10-2026", "INV-104", "Supplier D Traders", "Micro, Trader", "N", "", "3,00,000", "3,00,000", ""],
    ["01-09-2026", "INV-105", "Supplier E Forge", "Medium", "N", "", "5,00,000", "0", "30-10-2026"],
    ["01-06-2026", "INV-106", "Supplier A Castings", "Micro", "N", "", "40,000", "0", "10-06-2026"],
    ["01-07-2026", "INV-107", "Supplier F Polymers", "Small", "N", "", "60,000", "0", "01-09-2026"],
    ["15-02-2026", "INV-108", "Supplier F Polymers", "Small", "N", "", "70,000", "0", "20-04-2026"],
    ["01-12-2025", "INV-109", "Supplier G Gears", "Micro", "N", "", "25,000", "25,000", ""],
    ["20-11-2026", "INV-110", "Supplier H Unknown", "", "N", "", "15,000", "15,000", ""],
    ["25-11-2026", "INV-111", "", "Micro", "N", "", "9,000", "9,000", ""],
    ["20-11-2026", "INV-112", "Supplier J Springs", "Small", "Y", "", "5,000", "5,000", ""],
]
MATRIX = [["Demo Components (synthetic)"], ["Bills Payable"], [], HEADER, *BILLS, ["", "", "Grand Total", "", "", "", "", "", ""]]


def _pkg():
    res = read_payables(MATRIX)
    return run_payables_check(res.rows, AS_OF, "Demo (synthetic)", "salt", notes=res.notes)


def test_tax_year_end():
    assert tax_year_end(date(2026, 12, 19)) == date(2027, 3, 31)
    assert tax_year_end(date(2027, 3, 31)) == date(2027, 3, 31)
    assert tax_year_end(date(2027, 4, 1)) == date(2028, 3, 31)


def test_every_status_and_the_year_end_risk_are_exact():
    pkg = _pkg()
    t = pkg.totals
    assert t[OVERDUE_NOW] == Decimal("145000")          # INV-101 + INV-109 (earlier year)
    assert t[DUE_BEFORE_YEAR_END] == Decimal("250000")  # INV-102, due 9 Jan 2027
    assert t[DUE_AFTER_YEAR_END] == Decimal("80000")    # INV-103, 60 agreed days capped at 45
    assert t[PAID_LATE_LATER_YEAR] == Decimal("70000")  # INV-108
    assert t[PAID_LATE_SAME_YEAR] == Decimal("60000")   # INV-107
    assert t[PAID_ON_TIME] == Decimal("40000")          # INV-106
    assert t[STATUS_UNKNOWN] == Decimal("15000")
    assert t[NOT_COVERED_MEDIUM] == Decimal("500000")
    assert t[NOT_COVERED_TRADER] == Decimal("300000")
    assert pkg.at_risk_at_year_end == Decimal("370000")
    assert pkg.carried_from_earlier_years == Decimal("25000")
    assert pkg.gates["all_passed"] is True
    capped = next(p for p in pkg.portions if p.invoice_no == "INV-103")
    assert capped.due_date == date(2027, 5, 4) and "caps it at 45" in capped.note


def test_bad_rows_are_quarantined_with_reasons():
    reasons = {q["invoice_no"]: q["reason"] for q in _pkg().quarantine}
    assert reasons == {
        "INV-111": "Supplier missing",
        "INV-112": "Written agreement but agreed credit days missing",
    }


def test_no_supplier_name_reaches_the_outputs():
    pkg = _pkg()
    cells = " ".join(str(c) for ws in pkg.workbook.worksheets for r in ws.iter_rows(values_only=True) for c in r if c)
    for name in ("Supplier A Castings", "Supplier B Tools", "Supplier F Polymers", "Supplier E Forge"):
        assert name not in cells and name not in pkg.brief_html
    assert "VND_" in cells


def test_agrees_with_the_existing_p5_engine_at_year_end():
    """At 31 March, 'disallowed' in compute_p5 equals this module's unpaid past-due + paid late after year-end,
    for 15-day and 45-day bills accepted in the same tax year."""
    ye = date(2027, 3, 31)
    bills = [("01-01-2027", "N", "", "10,000", ""), ("10-03-2027", "N", "", "20,000", ""),
             ("01-02-2027", "Y", "45", "30,000", ""), ("01-03-2027", "Y", "45", "40,000", ""),
             ("01-01-2027", "N", "", "50,000", "20-04-2027"), ("01-03-2027", "N", "", "60,000", "05-03-2027")]
    rows = [{"supplier": f"S{i}", "msme_type": "Micro", "invoice_no": f"B{i}", "invoice_date": d,
             "written_agreement": wa, "agreed_days": days, "amount": amt,
             "outstanding": "0" if paid else amt, "payment_date": paid} for i, (d, wa, days, amt, paid) in enumerate(bills)]
    pkg = run_payables_check(rows, ye, "X", year_end=ye)
    mine = pkg.at_risk_at_year_end + pkg.totals[PAID_LATE_LATER_YEAR]
    invoices = [MsmePayableInvoice(invoice_id=f"B{i}", vendor_hash=f"VND_{i}", is_micro_or_small=True, written_agreement=wa == "Y",
                                   acceptance_date=d, amount_inr=amt, payment_date=paid or None)
                for i, (d, wa, days, amt, paid) in enumerate(bills)]
    p5 = compute_p5_section_43b_h_decimal(invoices, fiscal_year_end=ye)
    # 10,000 + 20,000 + 30,000 unpaid past due at 31 March, + 50,000 paid late in April.
    assert mine == p5["disallowed_43b_h_inr"] == Decimal("110000")


def test_missing_msme_type_column_is_refused():
    with pytest.raises(ValueError, match="MSME type"):
        read_payables([["Date", "Party's Name", "Bill Amount", "Pending Amount"], ["01-01-2027", "A", "1", "1"]])


def test_deliver_cli_with_stock_and_payables(tmp_path):
    from openpyxl import Workbook

    pay = Workbook()
    for r in MATRIX:
        pay.active.append(r)
    pay_path = tmp_path / "bills.xlsx"
    pay.save(pay_path)
    stock = tmp_path / "stock.csv"
    stock.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\nB-1,Bolt,10,2.50,2025-01-01\n",
                     encoding="utf-8")
    out = tmp_path / "out"
    assert deliver_main(["--input", str(stock), "--payables", str(pay_path), "--plant", "Demo", "--audit-date",
                         AS_OF.isoformat(), "--out-dir", str(out)]) == 0
    names = sorted(p.name for p in out.rglob("*") if p.is_file())
    assert "Demo_2026-12-19_43Bh_MSME_Payables.xlsx" in names and "Demo_2026-12-19_43Bh_Brief.html" in names
    assert "Demo_2026-12-19_CFO_Brief.html" in names


def test_deliver_writes_nothing_when_one_part_fails(tmp_path):
    bad = tmp_path / "bills.csv"
    bad.write_text("Date,Party's Name,Bill Amount\n01-01-2027,A,1\n", encoding="utf-8")
    stock = tmp_path / "stock.csv"
    stock.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\nB-1,Bolt,10,2.50,2025-01-01\n",
                     encoding="utf-8")
    out = tmp_path / "out"
    assert deliver_main(["--input", str(stock), "--payables", str(bad), "--plant", "Demo", "--out-dir", str(out)]) == 1
    assert not out.exists()


def test_a_payables_file_with_no_bills_is_not_delivered(tmp_path, capsys):
    """CodeRabbit PR #2: headings and no bills must not produce an empty 43B(h) report."""
    empty = tmp_path / "bills.csv"
    empty.write_text("Date,Party's Name,MSME Type,Bill Amount,Pending Amount\n", encoding="utf-8")
    out = tmp_path / "out"
    assert deliver_main(["--payables", str(empty), "--plant", "Demo", "--out-dir", str(out)]) == 2
    assert "No bills found" in capsys.readouterr().err
    assert not out.exists()


def _one(**fields):
    base = {"supplier": "Supplier K", "msme_type": "Micro", "invoice_no": "K-1", "written_agreement": "N"}
    return {**base, **fields}


def test_year_end_exposure_uses_the_due_date():
    """CodeRabbit PR #2: exposure is judged on the due date, not on today's status."""
    ye = date(2027, 3, 31)
    # Due exactly 31 March: still unpaid when the year closes means paid late, so it counts.
    due_on_ye = run_payables_check([_one(invoice_date="16-03-2027", amount="100", outstanding="100")],
                                   date(2027, 3, 20), "X", year_end=ye)
    assert due_on_ye.at_risk_at_year_end == Decimal("100")
    # Due 4 May (after year-end), viewed in June: overdue now, but not a year-end exposure.
    after_ye = run_payables_check([_one(invoice_date="20-03-2027", written_agreement="Y", agreed_days="45",
                                        amount="100", outstanding="100")], date(2027, 6, 1), "X", year_end=ye)
    assert after_ye.totals[OVERDUE_NOW] == Decimal("100")
    assert after_ye.at_risk_at_year_end == Decimal("0")


def test_unreadable_acceptance_date_is_quarantined_not_replaced():
    pkg = run_payables_check([_one(acceptance_date="31-02-2026", invoice_date="01-12-2026", amount="100",
                                   outstanding="100")], AS_OF, "X")
    assert [q["reason"] for q in pkg.quarantine] == ["Acceptance date unreadable"]


def test_pending_export_with_paid_amount_rebuilds_the_bill():
    pkg = run_payables_check([_one(invoice_date="01-12-2026", paid_amount="60", outstanding="40",
                                   payment_date="10-12-2026")], AS_OF, "X")
    assert pkg.totals["all"] == Decimal("100")
    assert pkg.totals[PAID_ON_TIME] == Decimal("60")


def test_impossible_amounts_are_quarantined():
    rows = [_one(invoice_no="K-1", invoice_date="01-12-2026", amount="100", outstanding="150"),
            _one(invoice_no="K-2", invoice_date="01-12-2026", amount="100", outstanding="40", paid_amount="50",
                 payment_date="05-12-2026")]
    reasons = {q["invoice_no"]: q["reason"] for q in run_payables_check(rows, AS_OF, "X").quarantine}
    assert reasons == {"K-1": "Pending amount is more than the bill amount: review by hand",
                       "K-2": "Paid and pending amounts do not add up to the bill amount: review by hand"}


def test_short_supplier_name_inside_an_invoice_number_is_redacted():
    pkg = run_payables_check([_one(supplier="3M", invoice_no="3M-001", invoice_date="01-12-2026", amount="100",
                                   outstanding="100")], AS_OF, "X")
    assert pkg.portions[0].invoice_no == "[***]-001"
    cells = " ".join(str(c) for ws in pkg.workbook.worksheets for r in ws.iter_rows(values_only=True) for c in r if c)
    assert "3M" not in cells and "3M" not in pkg.brief_html


def test_separate_runs_keep_separate_receipts(tmp_path):
    """CodeRabbit PR #2: a payables-only run must not overwrite the stock run's receipt."""
    import json

    from openpyxl import Workbook

    stock = tmp_path / "stock.csv"
    stock.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\nB-1,Bolt,10,2.50,2025-01-01\n",
                     encoding="utf-8")
    pay = Workbook()
    for r in MATRIX:
        pay.active.append(r)
    pay_path = tmp_path / "bills.xlsx"
    pay.save(pay_path)
    out = tmp_path / "out"
    common = ["--plant", "Demo", "--audit-date", AS_OF.isoformat(), "--out-dir", str(out)]
    assert deliver_main(["--input", str(stock), *common]) == 0
    assert deliver_main(["--payables", str(pay_path), *common]) == 0
    (stock_path,) = out.rglob("Demo_2026-12-19_summary.json")
    (pay_path,) = out.rglob("Demo_2026-12-19_43Bh_summary.json")
    assert stock_path.parent != pay_path.parent  # each run in its own folder
    stock_receipt = json.loads(stock_path.read_text())
    pay_receipt = json.loads(pay_path.read_text())
    assert stock_receipt["inr"]["total_book_value_inr"] == "25.00"
    assert pay_receipt["msmePayables43Bh"]["releaseChecks"]["all_passed"] is True


def test_brief_lists_at_most_eight_due_bills():
    rows = [_one(supplier=f"Supplier {i:02d}", invoice_no=f"Z-{i}", invoice_date="01-11-2026", amount="10",
                 outstanding="10") for i in range(20)]
    pkg = run_payables_check(rows, AS_OF, "X")
    assert pkg.brief_html.count("<td>Z-") == 8
    assert "+ 12 more bills" in pkg.brief_html


def test_supplier_name_in_the_plant_label_blocks_delivery():
    """CodeRabbit PR #2 round 3: the plant label is rendered, so it is checked too."""
    with pytest.raises(ValueError, match="release check failed"):
        run_payables_check([_one(supplier="Acme Castings", invoice_date="01-12-2026", amount="100",
                                 outstanding="100")], AS_OF, "Acme Castings unit (synthetic)")


def test_spacing_variants_of_a_supplier_name_are_redacted():
    pkg = run_payables_check([_one(supplier="Acme Castings", invoice_no="ACME  CASTINGS/77",
                                   invoice_date="01-12-2026", amount="100", outstanding="100")], AS_OF, "X")
    assert pkg.portions[0].invoice_no == "[***]/77"


def test_raw_msme_text_is_never_rendered():
    pkg = run_payables_check([_one(supplier="Supplier Q", msme_type="Micro - Supplier Q Udyam UDYAM-XX-00-1",
                                   invoice_date="01-12-2026", amount="100", outstanding="100")], AS_OF, "X")
    assert pkg.portions[0].msme_type == "Micro"
    cells = " ".join(str(c) for ws in pkg.workbook.worksheets for r in ws.iter_rows(values_only=True) for c in r if c)
    assert "UDYAM-XX" not in cells


def test_short_name_inside_another_suppliers_invoice_is_redacted():
    """CodeRabbit PR #2 round 3 follow-up: "3M" inside another supplier's invoice "INV3M001"."""
    rows = [_one(supplier="3M", invoice_no="A-1", invoice_date="01-12-2026", amount="100", outstanding="100"),
            _one(supplier="Supplier R", invoice_no="INV3M001", invoice_date="01-12-2026", amount="50",
                 outstanding="50")]
    pkg = run_payables_check(rows, AS_OF, "X")
    assert {p.invoice_no for p in pkg.portions} == {"A-1", "INV[***]001"}
    cells = " ".join(str(c) for ws in pkg.workbook.worksheets for r in ws.iter_rows(values_only=True) for c in r if c)
    assert "3M" not in cells and "3M" not in pkg.brief_html


def test_short_supplier_name_does_not_trip_on_the_redaction_marker():
    """CodeRabbit PR #2: supplier "LI" with invoice "LI-001" must deliver, not match inside the marker."""
    pkg = run_payables_check([_one(supplier="LI", invoice_no="LI-001", invoice_date="01-12-2026", amount="100",
                                   outstanding="100")], AS_OF, "X")
    assert pkg.portions[0].invoice_no == "[***]-001" and pkg.gates["all_passed"] is True


def test_punctuation_supplier_name_does_not_trip_on_the_redaction_marker():
    """CodeRabbit PR #2: supplier "*" with invoice "INV*-001" must deliver, not match inside "[***]"."""
    pkg = run_payables_check([_one(supplier="*", invoice_no="INV*-001", invoice_date="01-12-2026", amount="100",
                                   outstanding="100")], AS_OF, "X")
    assert pkg.portions[0].invoice_no == "INV[***]-001" and pkg.gates["all_passed"] is True


def test_a_name_is_not_searched_for_inside_a_marker_just_written():
    rows = [_one(supplier="ABC", invoice_no="ABC-1", invoice_date="01-12-2026", amount="100", outstanding="100"),
            _one(supplier="*", invoice_no="9", invoice_date="01-12-2026", amount="50", outstanding="50")]
    pkg = run_payables_check(rows, AS_OF, "X")
    assert pkg.portions[0].invoice_no == "[***]-1" and pkg.gates["all_passed"] is True


def test_a_long_invoice_number_is_never_cut_inside_a_marker():
    rows = [_one(supplier="ACME", invoice_no="X" * 37 + "ACME", invoice_date="01-12-2026", amount="100",
                 outstanding="100"),
            _one(supplier="*", invoice_no="9", invoice_date="01-12-2026", amount="50", outstanding="50")]
    pkg = run_payables_check(rows, AS_OF, "X")
    assert pkg.portions[0].invoice_no == "X" * 37 and pkg.gates["all_passed"] is True


def test_a_short_name_is_not_matched_across_two_fields():
    """Plant "Unit A" followed by invoice "B-1" must not read as supplier "AB"."""
    pkg = run_payables_check([_one(supplier="AB", invoice_no="B-1", invoice_date="01-12-2026", amount="100",
                                   outstanding="100")], AS_OF, "Unit A")
    assert pkg.gates["all_passed"] is True


def test_a_short_name_standing_in_the_plant_label_still_blocks():
    with pytest.raises(ValueError, match="no_supplier_names"):
        run_payables_check([_one(supplier="AB", invoice_no="1", invoice_date="01-12-2026", amount="100",
                                 outstanding="100")], AS_OF, "Unit A B")


def test_every_bill_carries_its_row_so_equal_invoice_numbers_stay_distinct():
    """CodeRabbit PR #2: redaction can make two invoice numbers identical; the row tells them apart."""
    rows = [_one(supplier="ACME", invoice_no="ACME-1", invoice_date="01-12-2026", amount="100", outstanding="100"),
            _one(supplier="ACME", invoice_no="acme-1", invoice_date="01-12-2026", amount="100", outstanding="100")]
    pkg = run_payables_check(rows, AS_OF, "X")
    assert [p.invoice_no for p in pkg.portions] == ["[***]-1", "[***]-1"]
    assert [p.row for p in pkg.portions] == [1, 2]
    for tab in ("02_Pay_Before_Year_End", "03_All_Bills"):
        ws = pkg.workbook[tab]
        header = next(r for r in ws.iter_rows(values_only=True) if r and r[0] == "Row")
        assert header[0] == "Row"
        body = [r for r in ws.iter_rows(values_only=True) if r and isinstance(r[0], int)]
        assert [r[0] for r in body] == [1, 2]


def test_payables_reader_names_the_dropped_total_rows():
    matrix = [["Date", "Party's Name", "MSME Type", "Bill Amount", "Pending Amount"],
              ["01-12-2026", "ACME", "Micro", "100", "100"],
              ["", "Grand Total", "", "", "100"]]
    res = read_payables(matrix)
    assert any("row(s) 3 of the file" in n for n in res.notes)


def test_a_supplier_called_total_with_a_date_is_kept():
    matrix = [["Date", "Party's Name", "MSME Type", "Bill Amount", "Pending Amount"],
              ["01-12-2026", "Total", "Micro", "100", "100"],
              ["", "Grand Total", "", "", "100"]]
    res = read_payables(matrix)
    assert [r["supplier"] for r in res.rows] == ["Total"]

