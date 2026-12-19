import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from engine.deliver import main as deliver_main
from engine.deliverables import run_full_audit
from engine.validation_gate import P1_HEADER_ALIASES, WORKBOOK_8_TABS, normalize_header_key

AUDIT = date(2026, 12, 19)
ROOT = Path(__file__).resolve().parents[1]


def _tally_rows():
    old = (AUDIT - timedelta(days=400)).strftime("%d-%b-%Y")
    recent = (AUDIT - timedelta(days=20)).strftime("%d-%b-%Y")
    return [
        {"Item Code": "BRG-1", "Particulars": "Bearing", "Closing Balance": "10 Nos", "Rate": "Rs. 1,23,456.78", "Last Voucher Date": old, "Supplier Name": "Supplier A Pvt Ltd"},
        {"Item Code": "SEAL-2", "Particulars": "=HYPERLINK(\"x\")", "Closing Balance": "4 Nos", "Rate": "₹4,500", "Last Voucher Date": recent, "Supplier Name": "Supplier B"},
        {"Item Code": "SP-2210", "Particulars": "Spindle drawbar", "Closing Balance": "1 Nos", "Rate": "Rs. 2,50,000/-", "Last Voucher Date": old, "Supplier Name": "Supplier C"},
        {"Item Code": "", "Particulars": "Blank SKU row", "Closing Balance": "5 Nos", "Rate": "100", "Last Voucher Date": old, "Supplier Name": "Supplier D"},
        {"Item Code": "TYPO-3", "Particulars": "Typo cost", "Closing Balance": "5 Nos", "Rate": "Rs..50", "Last Voucher Date": old, "Supplier Name": "Supplier E"},
    ]


def test_python_aliases_cover_every_sandbox_alias():
    ts = (ROOT / "src/utils/columnAliasResolver.ts").read_text(encoding="utf-8")
    p1 = ts[ts.index("P1_HEADER_ALIASES"):ts.index("P2_HEADER_ALIASES")]
    canon = {"Part_ID": "sku_code", "Part_Description": "item_name", "Closing_Stock_Qty": "qty_on_hand",
             "Unit_Cost_INR": "unit_cost_inr", "Last_Movement_Date": "last_movement_date"}
    for ts_field, py_field in canon.items():
        block = re.search(ts_field + r"\s*:\s*\[(.*?)\]", p1, re.S).group(1)
        for alias in re.findall(r"'([^']+)'", block):
            assert normalize_header_key(alias) in P1_HEADER_ALIASES[py_field], (ts_field, alias)


def test_tally_export_produces_exact_figures_and_eight_tabs():
    pkg = run_full_audit(_tally_rows(), AUDIT, "Test Plant")
    m = pkg.metrics
    bearing = Decimal("10") * Decimal("123456.78")
    seal = Decimal("4") * Decimal("4500")
    spare = Decimal("250000")
    assert m["total_book_value_inr"] == bearing + seal + spare
    assert m["idle_180d_non_spare_inr"] == bearing
    assert m["shielded_spares_inr"] == spare
    assert tuple(pkg.workbook.sheetnames) == WORKBOOK_8_TABS
    assert pkg.gates == {"workbook_sheet_count": 8, "workbook_tabs_match": True, "cfo_brief_present": True,
                         "sp_2210_shield_verified": True, "all_passed": True}


def test_spare_shield_formula_stripping_and_quarantine_reasons():
    pkg = run_full_audit(_tally_rows(), AUDIT, "Test Plant")
    wb = pkg.workbook
    col_a = lambda tab: [r[0] for r in wb[tab].iter_rows(min_row=5, values_only=True) if r and r[0]]
    assert "SP-2210" not in col_a("02_Idle_180d_Hitlist")
    assert "SP-2210" in col_a("06_Spares_Guard")
    texts = [c for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row if isinstance(c, str)]
    assert not any(t.startswith(("=", "+", "@")) for t in texts)
    trail = {r[0]: r[1] for r in wb["08_Audit_Trail"].iter_rows(values_only=True) if r and r[0]}
    assert trail["(blank)"] == "Blank SKU"
    assert trail["TYPO-3"] == "Unit cost missing or unreadable"
    vendor_values = {r["Supplier Name"] for r in _tally_rows()}
    rendered = pkg.brief_html + " ".join(texts)
    assert not any(v in rendered for v in vendor_values)


def test_deliver_cli_writes_workbook_brief_and_summary_from_csv_and_xlsx(tmp_path):
    rows = _tally_rows()
    csv_path = tmp_path / "stock.csv"
    csv_path.write_text(",".join(rows[0]) + "\n" + "\n".join(
        ",".join('"' + str(v).replace('"', '""') + '"' for v in r.values()) for r in rows), encoding="utf-8")
    xlsx_path = tmp_path / "stock.xlsx"
    wb = Workbook()
    wb.active.append(list(rows[0]))
    for r in rows:
        wb.active.append(list(r.values()))
    wb.save(xlsx_path)
    for src in (csv_path, xlsx_path):
        out = tmp_path / f"out_{src.suffix[1:]}"
        assert deliver_main(["--input", str(src), "--plant", "Hosur Unit 2", "--audit-date", AUDIT.isoformat(), "--out-dir", str(out)]) == 0
        (run,) = list(out.iterdir())  # one new folder per run
        assert run.name.startswith("Hosur_Unit_2_2026-12-19_run-")
        out = run
        files = sorted(p.name for p in out.iterdir())
        assert files[1:] == ["Hosur_Unit_2_2026-12-19_CFO_Brief.html",
                             "Hosur_Unit_2_2026-12-19_Operationalyst_Workbook.xlsx", "Hosur_Unit_2_2026-12-19_summary.json"]
        assert files[0].startswith("Case_Study_DRAFT_2026-12-19_") and "Hosur" not in files[0]
        assert load_workbook(out / files[2]).sheetnames == list(WORKBOOK_8_TABS)
