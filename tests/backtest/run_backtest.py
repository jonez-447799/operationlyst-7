"""Nightly backtest of the paid engine against exact synthetic ground truth.

Generates the 23 synthetic stock registers (canonical, Tally, SAP and Busy
layouts, 1,453 to 101,019 rows), runs each through the same path as
`python -m engine.deliver` (engine.erp_export -> run_full_audit, all release
gates), and compares book value, idle >180 days, 22% burn, shielded spares and
row counts to the paisa. Exits 1 on any mismatch or supplier-name leak.

    python -m tests.backtest.run_backtest [--report backtest-report.json]
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from engine.deliverables import build_case_study_html, run_full_audit
from engine.erp_export import load_export
from tests.backtest.generate_registers import AUDIT, generate

FIELDS = {
    "total_book": "total_book_value_inr",
    "dead_stock": "idle_180d_non_spare_inr",
    "burn_22": "carrying_burn_22_0_inr",
    "shielded": "shielded_spares_inr",
}


def run(work: Path) -> list[dict]:
    generate(work)
    results = []
    for f in sorted(work.glob("*.csv")):
        truth = json.loads((work / f"{f.stem}.truth.json").read_text())
        t0 = time.perf_counter()
        row: dict = {"file": f.name, "rows": truth["rows"]}
        try:
            pkg = run_full_audit(load_export(f).rows, AUDIT,
                                 "Backtest (synthetic)", "nightly")
            for key, metric in FIELDS.items():
                got = pkg.metrics[metric].quantize(Decimal("0.01"), ROUND_HALF_UP)
                row[key] = got == Decimal(truth[key])
            row["counts"] = len(pkg.items) == truth["valid"] and len(pkg.quarantine) == truth["quarantine"]
            # Every stock artefact the delivery command writes: brief, case study, workbook cells.
            cells = [str(c) for ws in pkg.workbook.worksheets for r in ws.iter_rows(values_only=True)
                     for c in r if isinstance(c, str)]
            outputs = "\n".join([pkg.brief_html, build_case_study_html(pkg), *cells]).upper()
            row["no_leak"] = not any(v.upper() in outputs for v in truth["vendor_names"])
            row["gates"] = pkg.gates.get("all_passed") is True
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            row["error"] = f"{type(exc).__name__}: {exc}"[:300]
        row["seconds"] = round(time.perf_counter() - t0, 2)
        row["pass"] = "error" not in row and all(row[k] for k in (*FIELDS, "counts", "no_leak", "gates"))
        results.append(row)
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", type=Path, default=None)
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        results = run(Path(tmp))
    passed = sum(r["pass"] for r in results)
    total_rows = sum(r["rows"] for r in results)
    for r in results:
        print(f"{'PASS' if r['pass'] else 'FAIL'}  {r['file']:<38} {r['rows']:>7} rows  {r['seconds']:>6}s  {r.get('error', '')}")
    print(f"\n{passed}/{len(results)} registers exact to the paisa ({total_rows:,} rows).")
    if args.report:
        args.report.write_text(json.dumps({"passed": passed, "files": len(results), "rows": total_rows,
                                           "results": results}, indent=1))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
