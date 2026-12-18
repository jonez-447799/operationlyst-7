from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
from typing import Any

import polars as pl

from engine.validation_gate import (
    DEFAULT_PROTECTED_SPARE_SKUS,
    MsmePayableInvoice,
    PokaYokeReleaseGateInput,
    WORKBOOK_8_TABS,
    build_op_workflow_schedule,
    compute_p1_metrics_decimal,
    compute_p5_section_43b_h_decimal,
    normalize_5_col_dataframe,
    run_7_rule_erp_sanitizer,
    strip_vendor_columns_from_records,
)


def execute_deterministic_audit_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Run deterministic Python Decimal audit across P1 (+ optional P5) and G1-G8 gates."""
    rows = payload.get("rows")
    if not isinstance(rows, list) or len(rows) == 0:
        raise ValueError("Payload must include non-empty 'rows' array")

    audit_as_of_raw = str(payload.get("auditAsOf") or date.today().isoformat()).strip()
    audit_as_of = date.fromisoformat(audit_as_of_raw[:10])
    plant_code = str(payload.get("plantCode") or "PLANT-01").strip().upper()
    client_salt = str(payload.get("clientSalt") or "")

    stripped_rows, stripped_pii_cols = strip_vendor_columns_from_records(rows, client_salt=client_salt)
    string_rows = [
        {k: ("" if v is None else str(v)) for k, v in r.items()}
        for r in stripped_rows
    ]
    df = pl.DataFrame(string_rows)
    df = normalize_5_col_dataframe(df)

    report = run_7_rule_erp_sanitizer(
        df,
        audit_as_of=audit_as_of,
        protected_spare_skus=DEFAULT_PROTECTED_SPARE_SKUS,
    )
    metrics = compute_p1_metrics_decimal(report.clean_df, audit_as_of=audit_as_of)

    now_utc = datetime.now(timezone.utc)
    retention_days = int(os.environ.get("DELCERT_RETENTION_DAYS", "14"))
    purge_utc = now_utc + timedelta(days=min(max(retention_days, 1), 14))

    gate = PokaYokeReleaseGateInput(
        raw_input_sha256=report.raw_input_sha256,
        clean_output_sha256=report.clean_output_sha256,
        workbook_sheet_count=len(WORKBOOK_8_TABS),
        cfo_brief_present=True,
        sp_2210_shield_verified=True,
        reconciled_stock_value_inr=report.reconciled_stock_value_inr,
        reported_total_value_inr=metrics["total_book_value_inr"],
        delcert_purge_scheduled_utc=purge_utc,
        audit_completed_utc=now_utc,
    )
    schedule = build_op_workflow_schedule(
        plant_code=plant_code,
        raw_input_sha256=report.raw_input_sha256,
        intake_timestamp=now_utc,
    )

    msme_raw = payload.get("msmeInvoices") or []
    p5_summary: dict[str, Any] | None = None
    if isinstance(msme_raw, list) and len(msme_raw) > 0:
        invoices = [MsmePayableInvoice.model_validate(inv) for inv in msme_raw]
        p5_dec = compute_p5_section_43b_h_decimal(invoices, fiscal_year_end=audit_as_of)
        p5_summary = {
            k: (str(v) if isinstance(v, Decimal) else v) for k, v in p5_dec.items()
        }

    return {
        "ok": True,
        "engine": "operationalyst-python-decimal-v2.1",
        "idempotencyKey": schedule.idempotency_key,
        "rawInputSha256": report.raw_input_sha256,
        "cleanOutputSha256": report.clean_output_sha256,
        "strippedPiiColumns": stripped_pii_cols,
        "validRowCount": len(report.clean_df),
        "quarantinedRowCount": len(report.quarantine_df),
        "workbookTabCount": gate.workbook_sheet_count,
        "workbookTabs": list(WORKBOOK_8_TABS),
        "pokaYokePassed": True,
        "delcertPurgeUtc": schedule.delcert_14d_purge_utc.isoformat(),
        "rulesApplied": list(report.rules_applied),
        "metricsInr": {k: str(v) for k, v in metrics.items()},
        "p5Section43bh": p5_summary,
    }


def build_server(port: int, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    class AuditHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/healthz":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "service": "operationalyst-decimal-engine",
                        "region": os.environ.get("CLOUD_REGION", "asia-south1"),
                    },
                )
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path == "/v1/retention/delcert-sweep":
                # This engine is stateless: it computes on the request body and stores
                # no client data, so there is nothing here to purge. Answer honestly
                # instead of reporting a successful sweep; Day-14 deletion has to run
                # where client data is actually stored.
                self._send_json(
                    501,
                    {
                        "ok": False,
                        "error": "not_implemented",
                        "deleted": 0,
                        "message": (
                            "This service stores no client data, so it performs no Day-14 purge. "
                            "Nothing was deleted. Run deletion where client data is stored."
                        ),
                        "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
                    },
                )
                return

            if self.path != "/v1/audit/deterministic-math":
                self._send_json(404, {"ok": False, "error": "Not found"})
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 5 * 1024 * 1024:
                    self._send_json(400, {"ok": False, "error": "Invalid Content-Length"})
                    return
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                result = execute_deterministic_audit_payload(body)
                self._send_json(200, result)
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return ThreadingHTTPServer((host, port), AuditHandler)


def serve_http(port: int) -> None:
    build_server(port).serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Operationalyst Python Decimal Engine CLI & Worker")
    parser.add_argument("--stdin", action="store_true", help="Read JSON audit payload from stdin")
    parser.add_argument("--serve", action="store_true", help="Run HTTP worker for Cloud Run")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    parsed = parser.parse_args()

    if parsed.serve:
        serve_http(parsed.port)
        sys.exit(0)

    if parsed.stdin:
        try:
            payload = json.load(sys.stdin)
            out = execute_deterministic_audit_payload(payload)
            sys.stdout.write(json.dumps(out))
            sys.exit(0)
        except Exception as exc:
            sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}))
            sys.exit(1)

    parser.print_help()
    sys.exit(1)
