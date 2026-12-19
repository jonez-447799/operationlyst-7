"""One-command delivery of the paid 48-hour audit.

    python -m engine.deliver --input client_stock.csv --plant "Hosur Unit 2" --audit-date 2026-12-31
    python -m engine.deliver --input stock.xlsx --payables bills_payable.xlsx --plant "Hosur Unit 2"

Reads a Tally Prime / SAP / Busy / canonical stock export (.csv or .xlsx; title
rows, Closing Balance bands and Grand Total rows are handled by engine.erp_export),
runs the Decimal engine, and writes into --out-dir (default: deliverables/,
which is git-ignored because it holds client data), each run in its own new folder
<out-dir>/<plant>_<date>_run-<UTC time>/ so an earlier delivery is never overwritten:

  <plant>_<date>_Operationalyst_Workbook.xlsx   8-tab statutory workbook
  <plant>_<date>_CFO_Brief.html                 2-page A4 brief (print to PDF)
  <plant>_<date>_summary.json                   stock run: headline figures and gate results
  Case_Study_DRAFT_<date>_<content hash>.html   anonymised one-page case study (no client name,
                                                even in the file name), to publish only with
                                                the client's written permission
  <plant>_<date>_43Bh_MSME_Payables.xlsx        with --payables: 43B(h) / 37(2)(g) check
  <plant>_<date>_43Bh_Brief.html                with --payables: one-page year-end brief
  <plant>_<date>_43Bh_summary.json              with --payables: its own receipt

Nothing is written if any G1-G8 release gate fails.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from engine.deliverables import ENGINE_VERSION, build_case_study_html, paise, run_full_audit
from engine.erp_export import load_export, read_matrix
from engine.msme_payables import PAYABLES_HEADERS, read_payables, run_payables_check
from engine.msme_payables import summary_dict as payables_summary


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Rows of a real export, with title rows, total rows and band headers handled."""
    return load_export(path).rows


def publish(outputs: dict[str, bytes], out_dir: Path, run_name: str) -> Path:
    """Write one delivery as a new folder, all files or none.

    The files are written into a hidden staging folder, which is then renamed to
    ``out_dir/<run_name>`` in a single step. An earlier delivery is never opened,
    replaced or deleted. An error or an interruption (even Ctrl+C) before the rename
    leaves at most an unfinished hidden folder; once the rename has happened the new
    delivery is complete. Either way there is never a mixed or missing delivery.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / run_name
    n = 1
    while final.exists():
        n += 1
        final = out_dir / f"{run_name}-{n}"
    staging = Path(tempfile.mkdtemp(prefix=".deliver-", dir=out_dir))
    try:
        for name, data in outputs.items():
            (staging / name).write_bytes(data)
        os.replace(staging, final)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return final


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
    try:
        audit_date = date.fromisoformat(args.audit_date)
        year_end = date.fromisoformat(args.year_end) if args.year_end else None
    except ValueError:
        print("NOT DELIVERED: --audit-date and --year-end must be dates written YYYY-MM-DD.", file=sys.stderr)
        return 1
    slug = re.sub(r"[^A-Za-z0-9]+", "_", args.plant).strip("_") or "Plant"
    stem = f"{slug}_{args.audit_date}"

    # Build everything in memory first; write nothing unless every check passes.
    # Each workflow writes its own receipt, so a later stock-only or payables-only
    # run never overwrites the record of the other one.
    outputs: dict[str, bytes] = {}
    receipts: dict[str, dict[str, Any]] = {}
    base = {"engine": ENGINE_VERSION, "plant": args.plant.strip() or "Plant 01", "auditAsOf": args.audit_date}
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
            # The case study is meant to be shared, so its file name carries no client name.
            # It is keyed to its own content, so a re-run with other wording never replaces
            # a draft that was already reviewed.
            case_bytes = build_case_study_html(pkg, args.sector, args.region).encode("utf-8")
            case_name = f"Case_Study_DRAFT_{args.audit_date}_{hashlib.sha256(case_bytes).hexdigest()[:8]}.html"
            stock_files = {
                f"{stem}_Operationalyst_Workbook.xlsx": pkg.workbook_bytes(),
                f"{stem}_CFO_Brief.html": pkg.brief_html.encode("utf-8"),
                case_name: case_bytes,
            }
            outputs.update(stock_files)
            receipts[f"{stem}_summary.json"] = {
                **base,
                "rows": {"received": pkg.rows_in, "valid": len(pkg.items), "quarantined": len(pkg.quarantine)},
                "inr": {k: str(paise(m[k])) for k in (
                    "total_book_value_inr", "idle_180d_non_spare_inr", "carrying_burn_22_0_inr",
                    "bank_dp_haircut_75_inr", "shielded_spares_inr")},
                "rawInputSha256": pkg.report.raw_input_sha256,
                "releaseGates": pkg.gates,
                "inputNotes": export.notes,
                "files": list(stock_files),
            }
        if args.payables:
            res = read_payables(read_matrix(args.payables, PAYABLES_HEADERS))
            if not res.rows:
                print("No bills found in the payables file.", file=sys.stderr)
                return 2
            ppkg = run_payables_check(res.rows, audit_date, args.plant, args.client_salt, year_end, res.notes)
            pay_files = {
                f"{stem}_43Bh_MSME_Payables.xlsx": ppkg.workbook_bytes(),
                f"{stem}_43Bh_Brief.html": ppkg.brief_html.encode("utf-8"),
            }
            outputs.update(pay_files)
            receipts[f"{stem}_43Bh_summary.json"] = {**base, "msmePayables43Bh": payables_summary(ppkg),
                                                     "files": list(pay_files)}
    except ValueError as exc:
        print(f"NOT DELIVERED: {exc}", file=sys.stderr)
        return 1

    for name, receipt in receipts.items():
        outputs[name] = json.dumps(receipt, indent=2).encode("utf-8")
    run_name = f"{stem}_run-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    try:
        run_dir = publish(outputs, args.out_dir, run_name)
    except OSError as exc:
        print(f"NOT DELIVERED: could not write the files ({exc}). Earlier deliveries were not touched.",
              file=sys.stderr)
        return 1
    summary = receipts if len(receipts) > 1 else next(iter(receipts.values()))
    print(json.dumps(summary, indent=2))
    print(f"\nDelivered to {run_dir}/ : review the files, then print each brief to PDF (A4).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
