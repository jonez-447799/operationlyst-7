"""One-command delivery of the paid 48-hour audit.

    python -m engine.deliver --input client_stock.csv --plant "Hosur Unit 2" --audit-date 2026-12-31
    python -m engine.deliver --input stock.xlsx --payables bills_payable.xlsx --plant "Hosur Unit 2"

Reads a Tally Prime / SAP / Busy / canonical stock export (.csv or .xlsx; title
rows, Closing Balance bands and Grand Total rows are handled by engine.erp_export),
runs the Decimal engine, and writes into --out-dir (default: deliverables/,
which is git-ignored because it holds client data):

  <plant>_<date>_Operationalyst_Workbook.xlsx   8-tab statutory workbook
  <plant>_<date>_CFO_Brief.html                 2-page A4 brief (print to PDF)
  <plant>_<date>_summary.json                   headline figures and gate results
  <plant>_<date>_Case_Study_DRAFT.html          anonymised one-page case study, to publish
                                                only with the client's written permission
  <plant>_<date>_43Bh_MSME_Payables.xlsx        with --payables: 43B(h) / 37(2)(g) check
  <plant>_<date>_43Bh_Brief.html                with --payables: one-page year-end brief

Nothing is written if any G1-G8 release gate fails.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from engine.deliverables import ENGINE_VERSION, build_case_study_html, paise, run_full_audit
from engine.erp_export import load_export, read_matrix
from engine.msme_payables import read_payables, run_payables_check
from engine.msme_payables import summary_dict as payables_summary


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Rows of a real export, with title rows, total rows and band headers handled."""
    return load_export(path).rows


def publish(outputs: dict[str, bytes], out_dir: Path) -> None:
    """Write every file or none: stage them in a hidden folder, then move them in.

    If a move fails part-way, the files already moved are removed again.
    """
    for name in outputs:
        if (out_dir / name).is_dir():
            raise IsADirectoryError(f"{out_dir / name} is a folder")
    out_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".deliver-", dir=out_dir))
    moved: list[Path] = []
    try:
        for name, data in outputs.items():
            (staging / name).write_bytes(data)
        for name in outputs:
            os.replace(staging / name, out_dir / name)
            moved.append(out_dir / name)
    except OSError:
        for target in moved:
            target.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Operationalyst paid-audit delivery (workbook + CFO brief)")
    ap.add_argument("--input", type=Path, help="Client stock export (.csv or .xlsx)")
    ap.add_argument("--payables", type=Path,
                    help="Optional bills-payable list (.csv or .xlsx) for the 43B(h) / 37(2)(g) MSME check")
    ap.add_argument("--plant", required=True, help="Plant / client label printed on the deliverables")
    ap.add_argument("--audit-date", default=date.today().isoformat(), help="Stock-as-of date, YYYY-MM-DD")
    ap.add_argument("--year-end", default="", help="Tax-year end for the MSME check (default: the 31 March after --audit-date)")
    ap.add_argument("--out-dir", type=Path, default=Path("deliverables"))
    ap.add_argument("--client-salt", default="", help="Per-client salt for supplier-name hashing")
    ap.add_argument("--sector", default="[sector, e.g. CNC machine shop]", help="Case-study sector, as the client agrees")
    ap.add_argument("--region", default="[region, e.g. Hosur]", help="Case-study region, as the client agrees")
    args = ap.parse_args(argv)
    if not args.input and not args.payables:
        ap.error("give --input (stock export), --payables (bills payable), or both")
    audit_date = date.fromisoformat(args.audit_date)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", args.plant).strip("_") or "Plant"
    stem = f"{slug}_{args.audit_date}"

    # Build everything in memory first; write nothing unless every check passes.
    outputs: dict[str, bytes] = {}
    summary: dict[str, Any] = {"engine": ENGINE_VERSION, "plant": args.plant.strip() or "Plant 01",
                               "auditAsOf": args.audit_date}
    try:
        if args.input:
            export = load_export(args.input)
            if not export.rows:
                print("No rows found in the stock file.", file=sys.stderr)
                return 2
            for note in export.notes:
                print(f"Note: {note}")
            pkg = run_full_audit(export.rows, audit_date, args.plant, args.client_salt)
            m = pkg.metrics
            outputs[f"{stem}_Operationalyst_Workbook.xlsx"] = pkg.workbook_bytes()
            outputs[f"{stem}_CFO_Brief.html"] = pkg.brief_html.encode("utf-8")
            outputs[f"{stem}_Case_Study_DRAFT.html"] = build_case_study_html(pkg, args.sector, args.region).encode("utf-8")
            summary.update({
                "rows": {"received": pkg.rows_in, "valid": len(pkg.items), "quarantined": len(pkg.quarantine)},
                "inr": {k: str(paise(m[k])) for k in (
                    "total_book_value_inr", "idle_180d_non_spare_inr", "carrying_burn_22_0_inr",
                    "bank_dp_haircut_75_inr", "shielded_spares_inr")},
                "rawInputSha256": pkg.report.raw_input_sha256,
                "releaseGates": pkg.gates,
                "inputNotes": export.notes,
            })
        if args.payables:
            res = read_payables(read_matrix(args.payables))
            year_end = date.fromisoformat(args.year_end) if args.year_end else None
            ppkg = run_payables_check(res.rows, audit_date, args.plant, args.client_salt, year_end, res.notes)
            outputs[f"{stem}_43Bh_MSME_Payables.xlsx"] = ppkg.workbook_bytes()
            outputs[f"{stem}_43Bh_Brief.html"] = ppkg.brief_html.encode("utf-8")
            summary["msmePayables43Bh"] = payables_summary(ppkg)
    except ValueError as exc:
        print(f"NOT DELIVERED: {exc}", file=sys.stderr)
        return 1

    summary["files"] = list(outputs)
    outputs[f"{stem}_summary.json"] = json.dumps(summary, indent=2).encode("utf-8")
    try:
        publish(outputs, args.out_dir)
    except OSError as exc:
        print(f"NOT DELIVERED: could not write the files ({exc}). No new file was left behind.", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    print(f"\nDelivered to {args.out_dir}/ : review the files, then print each brief to PDF (A4).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
