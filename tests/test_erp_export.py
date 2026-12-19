"""Real-export reading: Tally title rows, Closing Balance bands, total rows,
name-only items, and the case-study draft built from a real run."""
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import Workbook

from engine.deliver import main as deliver_main
from engine.deliverables import build_case_study_html, run_full_audit
from engine.erp_export import MISSING_DATE_HELP, load_export, rows_from_matrix

TALLY_TITLE = [
    ["Demo Components Pvt Ltd (synthetic)"],
    ["Stock Summary"],
    ["1-Apr-2026 to 19-Dec-2026"],
    [],
    ["", "Opening Balance", "", "", "Inwards", "", "", "Outwards", "", "", "Closing Balance", "", "", ""],
    ["Particulars", "Quantity", "Rate", "Value", "Quantity", "Rate", "Value", "Quantity", "Rate", "Value",
     "Quantity", "Rate", "Value", "Last Voucher Date"],
]
ITEMS = [
    # name, opening qty (must be ignored), closing qty, closing rate, last voucher date
    ("Bearing 6205 ZZ", "999 Nos", "400 Nos", "120.00", date(2026, 3, 1)),
    ("Spindle motor spare SP-2210", "9 Nos", "2 Nos", "2,40,000.00", date(2025, 1, 10)),
    ("MS Plate 10mm", "9,999 Kgs", "2,500 Kgs", "68.00", date(2026, 11, 30)),
    ("Coolant Concentrate 20L", "99 Nos", "40 Nos", "4,500.00", date(2025, 6, 15)),
]


def _tally_matrix():
    m = [list(r) for r in TALLY_TITLE]
    for name, opening, qty, rate, moved in ITEMS:
        m.append([name, opening, "1", "1", "", "", "", "", "", "", qty, rate, "", moved.isoformat()])
    m.append(["Grand Total", "", "", "", "", "", "", "", "", "", "", "", "8,78,000.00", ""])
    return m


def test_tally_layout_uses_closing_columns_and_drops_titles_and_totals():
    res = rows_from_matrix(_tally_matrix())
    assert res.header_row_number == 6
    assert len(res.rows) == 4
    first = res.rows[0]
    assert first["closing_qty"] == "400 Nos" and first["closing_rate"] == "120.00"
    assert first["sku_code"] == "Bearing 6205 ZZ"
    # A critical-spare code inside the item name becomes the code, so the shield applies.
    assert res.rows[1]["sku_code"] == "SP-2210"
    assert any("Grand" in n or "total" in n for n in res.notes)


def test_tally_layout_gives_exact_figures_through_the_engine():
    pkg = run_full_audit(rows_from_matrix(_tally_matrix()).rows, date(2026, 12, 19), "Demo (synthetic)")
    m = pkg.metrics
    assert m["total_book_value_inr"] == Decimal("878000")
    assert m["shielded_spares_inr"] == Decimal("480000")
    assert m["idle_180d_non_spare_inr"] == Decimal("228000")  # bearing 48,000 + coolant 1,80,000
    assert pkg.gates["all_passed"] is True


def test_export_without_movement_date_is_refused_with_guidance():
    matrix = [["Item Code", "Description", "Qty", "Rate"], ["A-1", "Widget", "5", "10"]]
    with pytest.raises(ValueError) as exc:
        rows_from_matrix(matrix)
    assert str(exc.value) == MISSING_DATE_HELP


def test_one_cell_title_above_headers_does_not_rename_quantity():
    matrix = [["Inventory sales report"], ["Item Code", "Description", "Quantity", "Rate", "Last Issue Date"],
              ["A-1", "Widget", "5", "10", "2026-01-01"]]
    row = rows_from_matrix(matrix).rows[0]
    assert row["Quantity"] == "5" and "sku_code" not in row


def test_semicolon_csv_and_xlsx_read_the_same(tmp_path):
    csv_path = tmp_path / "busy.csv"
    csv_path.write_text("Item Code;Item Name;Closing Qty;Rate;Last Movement Date\nB-1;Bolt;10;2.50;2025-01-01\n",
                        encoding="utf-8")
    wb = Workbook()
    for r in [["Busy export"], ["Item Code", "Item Name", "Closing Qty", "Rate", "Last Movement Date"],
              ["B-1", "Bolt", "10", "2.50", "2025-01-01"]]:
        wb.active.append(r)
    xlsx_path = tmp_path / "busy.xlsx"
    wb.save(xlsx_path)
    assert load_export(csv_path).rows == load_export(xlsx_path).rows


def test_case_study_draft_is_anonymised_and_marked_draft():
    plant = "Very Secret Plant Name (synthetic)"
    pkg = run_full_audit(rows_from_matrix(_tally_matrix()).rows, date(2026, 12, 19), plant)
    page = build_case_study_html(pkg, "CNC machine shop", "Hosur")
    assert "DRAFT" in page and "written permission" in page
    assert plant not in page
    assert "Bearing" not in page and "SP-2210" not in page
    assert "₹2.28 lakh" in page  # idle stock, from the engine's own Decimal figure
    # CodeRabbit PR #2: the shareable draft carries no run fingerprint that could tie it to the named brief.
    assert pkg.report.raw_input_sha256[:8] not in page


def test_deliver_cli_on_tally_layout_writes_case_study(tmp_path):
    wb = Workbook()
    for r in _tally_matrix():
        wb.active.append(r)
    src = tmp_path / "stock_summary.xlsx"
    wb.save(src)
    out = tmp_path / "out"
    assert deliver_main(["--input", str(src), "--plant", "Demo (synthetic)", "--audit-date", "2026-12-19",
                         "--out-dir", str(out)]) == 0
    names = sorted(p.name for p in out.rglob("*") if p.is_file())
    case = [n for n in names if n.startswith("Case_Study_DRAFT_")]
    assert len(case) == 1 and "Demo" not in case[0]  # shareable file name carries no client name
    assert any(n.endswith("_CFO_Brief.html") for n in names)


def test_deliver_cli_refuses_export_without_dates(tmp_path, capsys):
    src = tmp_path / "no_dates.csv"
    src.write_text("Item Code,Description,Qty,Rate\nA-1,Widget,5,10\n", encoding="utf-8")
    assert deliver_main(["--input", str(src), "--plant", "X", "--out-dir", str(tmp_path / "o")]) == 1
    assert "NOT DELIVERED" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_semicolon_csv_with_title_rows_and_indian_amounts(tmp_path):
    """CodeRabbit PR #2: csv.Sniffer failed when one-cell title rows came first."""
    path = tmp_path / "titled.csv"
    path.write_text("Demo Components\nStock Summary\nItem Code;Item Name;Closing Qty;Rate;Last Movement Date\n"
                    "B-1;Bolt;10;1,20,000.00;2025-01-01\nB-2;Nut;5;2,50,000.00;2025-01-01\n", encoding="utf-8")
    res = load_export(path)
    assert res.header_row_number == 3
    assert [r["Rate"] for r in res.rows] == ["1,20,000.00", "2,50,000.00"]


def test_code_only_export_gets_a_description_and_runs():
    """CodeRabbit PR #2: an export with a code but no name column must still pass R1."""
    matrix = [["Item Code", "Qty", "Rate", "Last Movement Date"], ["B-1", "10", "2.50", "2025-01-01"]]
    res = rows_from_matrix(matrix)
    assert res.rows[0]["item_name"] == "B-1"
    pkg = run_full_audit(res.rows, date(2026, 12, 19), "Demo (synthetic)")
    assert pkg.metrics["total_book_value_inr"] == Decimal("25.00")


def test_two_spare_codes_in_one_name_still_shield_the_item():
    """CodeRabbit PR #2: a name with two protected codes must not fall back to the plain name."""
    from engine.validation_gate import DEFAULT_PROTECTED_SPARE_SKUS

    second = sorted(DEFAULT_PROTECTED_SPARE_SKUS - {"SP-2210"})[0]
    matrix = [["Particulars", "Closing Qty", "Rate", "Last Voucher Date"],
              [f"Spindle kit SP-2210 with {second}", "1", "1,00,000", "2024-01-01"]]
    rows = rows_from_matrix(matrix).rows
    assert rows[0]["sku_code"] == "SP-2210"
    pkg = run_full_audit(rows, date(2026, 12, 19), "Demo (synthetic)")
    assert pkg.metrics["shielded_spares_inr"] == Decimal("100000")
    assert pkg.metrics["idle_180d_non_spare_inr"] == Decimal("0")


def test_bad_audit_date_is_refused_cleanly(tmp_path, capsys):
    src = tmp_path / "stock.csv"
    src.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\nB-1,Bolt,10,2.50,2025-01-01\n",
                   encoding="utf-8")
    assert deliver_main(["--input", str(src), "--plant", "Demo", "--audit-date", "31-12-2026",
                         "--out-dir", str(tmp_path / "o")]) == 1
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_quoted_fields_after_comma_space_stay_whole(tmp_path):
    """CodeRabbit PR #2 round 3: '..., "Bolt, washer", ...' must stay one field."""
    path = tmp_path / "spaced.csv"
    path.write_text('Item Code, Item Name, Closing Qty, Rate, Last Movement Date\n'
                    'B-1, "Bolt, washer", 10, 2.50, 2025-01-01\n', encoding="utf-8")
    row = load_export(path).rows[0]
    assert row["Item Name"] == "Bolt, washer" and row["Last Movement Date"] == "2025-01-01"


def test_single_quoted_semicolon_fields_stay_whole(tmp_path):
    path = tmp_path / "single.csv"
    path.write_text("Item Code;Item Name;Closing Qty;Rate;Last Movement Date\n"
                    "B-1;'Bolt; washer';10;2.50;2025-01-01\nB-2;'Nut; hex';5;1.00;2025-01-01\n", encoding="utf-8")
    assert [r["Item Name"] for r in load_export(path).rows] == ["Bolt; washer", "Nut; hex"]


def test_ragged_semicolon_file_with_indian_amounts_finds_its_header(tmp_path):
    """CodeRabbit PR #2 round 3: comma must not win on ragged semicolon rows full of 1,20,000.00."""
    rows = ["B-1;Bolt;10;1,20,000.00;2025-01-01", "B-2;Nut;5;2,50,000.00", "B-3;X;5;3,50,000.00;2025-01-01;x",
            "B-4;Y;5;4,50,000.00", "B-5;Z;5;5,50,000.00", "B-6;W;5;6,50,000.00;2025-01-01"]
    path = tmp_path / "ragged.csv"
    path.write_text("Demo\nStock Summary\nItem Code;Item Name;Closing Qty;Rate;Last Movement Date\n"
                    + "\n".join(rows) + "\n", encoding="utf-8")
    assert load_export(path).header_row_number == 3


def test_case_study_name_follows_its_content(tmp_path):
    """CodeRabbit PR #2 round 3: different sector wording must not overwrite a reviewed draft."""
    src = tmp_path / "stock.csv"
    src.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\nB-1,Bolt,10,2.50,2025-01-01\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    base = ["--input", str(src), "--plant", "Demo", "--audit-date", "2026-12-19", "--out-dir", str(out)]
    assert deliver_main([*base, "--sector", "CNC machine shop"]) == 0
    assert deliver_main([*base, "--sector", "Forging unit"]) == 0
    assert len([p for p in out.rglob("Case_Study_DRAFT_*")]) == 2


def _stock_csv(tmp_path):
    src = tmp_path / "stock.csv"
    src.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\nB-1,Bolt,10,2.50,2025-01-01\n",
                   encoding="utf-8")
    return src


def test_rerun_never_touches_an_earlier_delivery(tmp_path):
    """CodeRabbit PR #2: each run is its own folder, so a re-run cannot mix, replace or delete earlier files."""
    import engine.deliver as deliver

    out = tmp_path / "out"
    first = deliver.publish({"a.txt": b"old a"}, out, "run")
    second = deliver.publish({"a.txt": b"new a", "b.txt": b"new b"}, out, "run")
    assert first != second and second.name == "run-2"
    assert (first / "a.txt").read_bytes() == b"old a"
    assert sorted(p.name for p in second.iterdir()) == ["a.txt", "b.txt"]


@pytest.mark.parametrize("error", [OSError("disk full"), KeyboardInterrupt()])
def test_failed_or_interrupted_publish_leaves_no_new_folder(tmp_path, monkeypatch, error):
    """CodeRabbit PR #2: an error or Ctrl+C mid-publish leaves earlier deliveries as they were and no partial run."""
    import engine.deliver as deliver

    out = tmp_path / "out"
    earlier = deliver.publish({"a.txt": b"old a"}, out, "earlier")

    def boom(src, dst):
        raise error

    monkeypatch.setattr(deliver.os, "replace", boom)
    with pytest.raises(type(error)):
        deliver.publish({"a.txt": b"new a"}, out, "later")
    assert sorted(p.name for p in out.iterdir()) == ["earlier"]
    assert (earlier / "a.txt").read_bytes() == b"old a"


def test_cli_reports_a_write_failure(tmp_path, monkeypatch, capsys):
    import engine.deliver as deliver

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(deliver.os, "replace", boom)
    assert deliver_main(["--input", str(_stock_csv(tmp_path)), "--plant", "Demo", "--out-dir",
                         str(tmp_path / "out")]) == 1
    assert "NOT DELIVERED" in capsys.readouterr().err
    assert list((tmp_path / "out").iterdir()) == []


def test_literal_apostrophes_do_not_change_the_quote_character(tmp_path):
    """CodeRabbit PR #2: 'Bolt' as data must not make ' the quote character for "Nut, hex"."""
    path = tmp_path / "mixed.csv"
    path.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\n"
                    "B-1,'Bolt',10,2.50,2025-01-01\nB-2,\"Nut, hex\",5,1.00,2025-01-01\n", encoding="utf-8")
    rows = load_export(path).rows
    assert [r["Item Name"] for r in rows] == ["'Bolt'", "Nut, hex"]
    assert rows[1]["Last Movement Date"] == "2025-01-01"


def test_a_fully_single_quoted_export_is_read_on_a_tie(tmp_path):
    """CodeRabbit PR #2: both quote readings split this file equally; the quoted numbers decide."""
    path = tmp_path / "single.csv"
    path.write_text("Item Code;Item Name;Closing Qty;Rate;Last Movement Date\n"
                    "'B-1';'Bolt';'10';'2.50';'2025-01-01'\n", encoding="utf-8")
    rows = load_export(path).rows
    assert rows[0]["Item Code"] == "B-1" and rows[0]["closing_qty"] == "10" and rows[0]["Rate"] == "2.50"
    assert rows[0]["Last Movement Date"] == "2025-01-01"


def test_a_literal_apostrophe_name_stays_data_on_a_tie(tmp_path):
    path = tmp_path / "names.csv"
    path.write_text("Item Code,Item Name,Closing Qty,Rate,Last Movement Date\n"
                    "B-1,'Bolt',10,2.50,2025-01-01\nB-2,Nut,5,1.00,2025-01-01\n", encoding="utf-8")
    rows = load_export(path).rows
    assert [r["Item Name"] for r in rows] == ["'Bolt'", "Nut"]


def test_an_item_named_total_with_a_date_is_kept():
    """CodeRabbit PR #2: only a subtotal-shaped row (total label, no movement date) is dropped."""
    matrix = [["Item Code", "Item Name", "Closing Qty", "Rate", "Last Movement Date"],
              ["TOTAL", "Total", "4", "10.00", "2024-01-01"],
              ["B-1", "Bolt", "10", "2.50", "2025-01-01"],
              ["", "Grand Total", "", "", ""]]
    res = rows_from_matrix(matrix)
    assert [r["Item Code"] for r in res.rows] == ["TOTAL", "B-1"]
    # CodeRabbit PR #2: the operator is told which row was dropped, so a real item can be repaired.
    assert any("row(s) 4 of the file" in n for n in res.notes)

