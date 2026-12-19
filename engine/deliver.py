"""One-command delivery of the paid 48-hour audit.

    python -m engine.deliver --input client_stock.csv --plant "Hosur Unit 2" --audit-date 2026-12-31

Reads a Tally Prime / SAP / Busy / canonical stock export (.csv or .xlsx; title
rows, Closing Balance bands and Grand Total rows are handled by engine.erp_export),
runs the Decimal engine, and writes into --out-dir (default: deliverables/,
which is git-ignored because it holds client data):

  <plant>_<date>_Operationalyst_Workbook.xlsx   8-tab statutory workbook
  <plant>_<date>_CFO_Brief.html                 2-page A4 brief (print to PDF)
  <plant>_<date>_summary.json                   headline figures and gate results
  <plant>_<date>_Case_Study_DRAFT.html          anonymised one-page case study, to publish
                                                only with the client's written permission

Nothing is written if any G1-G8 release gate fails.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from engine.deliverables import ENGINE_VERSION, build_case_study_html, paise, run_full_audit
from engine.erp_export import load_export


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Rows of a real export, with title rows, total rows and band headers handled."""
    return load_export(path).rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Operationalyst paid-audit delivery (workbook + CFO brief)")
    ap.add_argument("--input", required=True, type=Path, help="Client stock export (.csv or .xlsx)")
    ap.add_argument("--plant", required=True, help="Plant / client label printed on the deliverables")
    ap.add_argument("--audit-date", default=date.today().isoformat(), help="Stock-as-of date, YYYY-MM-DD")
    ap.add_argument("--out-dir", type=Path, default=Path("deliverables"))
    ap.add_argument("--client-salt", default="", help="Per-client salt for supplier-name hashing")
    ap.add_argument("--sector", default="[sector, e.g. CNC machine shop]", help="Case-study sector, as the client agrees")
    ap.add_argument("--region", default="[region, e.g. Hosur]", help="Case-study region, as the client agrees")
    args = ap.parse_args(argv)

    try:
        export = load_export(args.input)
    except ValueError as exc:
        print(f"NOT DELIVERED: {exc}", file=sys.stderr)
        return 1
    rows = export.rows
    if not rows:
        print("No rows found in the input file.", file=sys.stderr)
        return 2
    for note in export.notes:
        print(f"Note: {note}")
    try:
        pkg = run_full_audit(rows, date.fromisoformat(args.audit_date), args.plant, args.client_salt)
    except ValueError as exc:
        print(f"NOT DELIVERED: {exc}", file=sys.stderr)
        return 1

    slug = re.sub(r"[^A-Za-z0-9]+", "_", args.plant).strip("_") or "Plant"
    stem = f"{slug}_{args.audit_date}"
    args.out_dir.mkdir(parents=True, exist_ok=True)
    wb_path = args.out_dir / f"{stem}_Operationalyst_Workbook.xlsx"
    brief_path = args.out_dir / f"{stem}_CFO_Brief.html"
    summary_path = args.out_dir / f"{stem}_summary.json"
    case_path = args.out_dir / f"{stem}_Case_Study_DRAFT.html"
    wb_path.write_bytes(pkg.workbook_bytes())
    brief_path.write_text(pkg.brief_html, encoding="utf-8")
    case_path.write_text(build_case_study_html(pkg, args.sector, args.region), encoding="utf-8")
    m = pkg.metrics
    summary = {
        "engine": ENGINE_VERSION,
        "plant": pkg.plant_name,
        "auditAsOf": args.audit_date,
        "rows": {"received": pkg.rows_in, "valid": len(pkg.items), "quarantined": len(pkg.quarantine)},
        "inr": {k: str(paise(m[k])) for k in (
            "total_book_value_inr", "idle_180d_non_spare_inr", "carrying_burn_22_0_inr",
            "bank_dp_haircut_75_inr", "shielded_spares_inr")},
        "rawInputSha256": pkg.report.raw_input_sha256,
        "releaseGates": pkg.gates,
        "inputNotes": export.notes,
        "files": [wb_path.name, brief_path.name, case_path.name],
    }
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"\nDelivered to {args.out_dir}/ : review both files, then print the brief to PDF (A4).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
