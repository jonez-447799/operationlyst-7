from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, model_validator

IST = ZoneInfo("Asia/Kolkata")

REQUIRED_COLUMNS = [
    "sku_code",
    "item_name",
    "qty_on_hand",
    "unit_cost_inr",
    "last_movement_date",
]

VENDOR_PII_COLUMNS = frozenset(
    {
        "vendor_name",
        "supplier_name",
        "party_gstin",
        "vendor_phone",
        "supplier_gstin",
        "vendor_gstin",
    }
)

CRITICAL_18_CNC_VMC_SPARES = frozenset(
    {
        "MRO-SIEM-PLC-840D",
        "MRO-FANUC-SRV-09",
        "MRO-INDUCT-SCR-12",
        "MRO-NSK-7018-CTY",
        "MRO-REX-PV7-HYD",
        "MRO-MAZAK-SPN-01",
        "MRO-HAAS-ENC-02",
        "MRO-DMG-ATC-03",
        "MRO-MITS-DRV-04",
        "MRO-HEID-SCL-05",
        "MRO-THK-BLS-06",
        "MRO-BOSCH-PROP-07",
        "MRO-FAG-7214-08",
        "MRO-OMRON-SAF-10",
        "MRO-ABB-VFD-11",
        "MRO-SMC-PNEU-13",
        "MRO-REN-PRB-14",
        "MRO-SCHUNK-CHK-15",
    }
)

DEFAULT_PROTECTED_SPARE_SKUS = frozenset({"SP-2210"}) | CRITICAL_18_CNC_VMC_SPARES

WORKBOOK_8_TABS = (
    "01_Exec_Health",
    "02_Idle_180d_Hitlist",
    "03_CARO_Bank_DP",
    "04_AS2_NRV_Ageing",
    "05_Freight_Audit",
    "06_Spares_Guard",
    "07_Reorder_Cap",
    "08_Audit_Trail",
)

PUBLIC_SHOWCASE_BENCHMARK = {
    "sku_count": 1420,
    "book_stock_inr": Decimal("68500000.00"),
    "net_cash_trap_inr": Decimal("11800000.00"),
    "annual_burn_inr": Decimal("2596000.00"),
    "dp_risk_inr": Decimal("8850000.00"),
    "freight_leak_inr": Decimal("940000.00"),
    "shielded_spares_inr": Decimal("2450000.00"),
    "shielded_spares_count": 18,
}

INTERNAL_QA_BATCH_OP_2026_001 = {
    "batch_id": "OP-2026-001",
    "sku_count": 420,
    "book_stock_inr": Decimal("98700000.00"),
    "dead_stock_inr": Decimal("20300000.00"),
    "annual_burn_inr": Decimal("4462000.00"),
    "bin_shortage_inr": Decimal("2740000.00"),
}

_OWASP_LEADING_TRIGGER_RE = re.compile(r"^[\s\x00-\x1f]*[=+\-@\t\r|]+")
_TRAILING_PAISE_SLASH_RE = re.compile(r"/-\s*$")
# Unit words ERP exports append to quantities (Tally: "13062 Nos"); same list as the TS parser.
_UNIT_SUFFIX_RE = re.compile(r"\s*\b(nos|kg|kgs|mtr|mtrs|pcs|boxes|units|ltr|ltrs)\b\.?\s*$", re.IGNORECASE)
# "Rs" / "Rs." is stripped only as a prefix to a number ("Rs. 2,50,000", "Rs.2,50,000")
# or as a trailing suffix ("2,50,000 Rs"), so a typo like "Rs..50" stays invalid.
_CURRENCY_RE = re.compile(r"(?:₹|\bINR\b|\bRS\b\.?(?=\s*[-+(\d])|\bRS\b\.?\s*$)", re.IGNORECASE)


def quantize_paise(val: Decimal) -> Decimal:
    """Round a finite Decimal to exact 2-decimal paise using ROUND_HALF_UP."""
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def strip_owasp_formula_prefix(val: object) -> str:
    """OP-13: Recursively strip dangerous OWASP CSV/Excel formula prefixes (=, +, -, @, \\t, \\r, |)."""
    if val is None:
        return ""
    cleaned = str(val)
    while True:
        updated = _OWASP_LEADING_TRIGGER_RE.sub("", cleaned)
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned.strip()


def parse_indian_erp_date(val: object) -> date | None:
    """Parse ISO YYYY-MM-DD and Indian ERP formats (DD/MM/YYYY, DD-MM-YYYY, DD/MM/YY, DD-MMM-YYYY)."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    raw = str(val).strip()
    if not raw:
        return None
    date_part = raw.split("T")[0].split(" ")[0].strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    for fmt in ("%d-%b-%Y", "%d/%b/%Y", "%d %b %Y", "%d-%b-%y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def parse_strict_decimal(val: object) -> Decimal:
    """Parse numeric values into exact Decimal with zero IEEE-754 float drift."""
    if isinstance(val, bool):
        raise ValueError("Boolean is not a valid numeric amount")
    if isinstance(val, Decimal):
        if val.is_nan() or val.is_infinite():
            raise ValueError("Non-finite Decimal is forbidden")
        return val
    if isinstance(val, float):
        raise ValueError("Raw float rejected; pass Decimal or string from ERP export")
    if isinstance(val, int):
        return Decimal(val)
    if isinstance(val, str):
        # Peel off the "/-" suffix, accounting brackets and currency markers in any
        # order until nothing changes, so "₹(2,50,000)", "(2,50,000 Rs)",
        # "2,50,000 Rs/-" and "2,50,000/- Rs" all parse; "Rs..50" stays invalid.
        cleaned = val.strip()
        negative_brackets = False
        for _ in range(4):
            before = cleaned
            cleaned = _UNIT_SUFFIX_RE.sub("", _TRAILING_PAISE_SLASH_RE.sub("", cleaned)).strip()
            if cleaned.startswith("(") and cleaned.endswith(")"):
                negative_brackets = True
                cleaned = cleaned[1:-1].strip()
            cleaned = _CURRENCY_RE.sub("", cleaned).strip()
            if cleaned == before:
                break
        cleaned = cleaned.replace(",", "").strip()
        if negative_brackets:
            cleaned = "-" + cleaned
        if not cleaned or cleaned.lower() in {"nan", "inf", "-inf", "+inf", "null", "none", "tbd"}:
            raise ValueError(f"Invalid numeric string: {val!r}")
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Unparseable decimal string: {val!r}") from exc
        if dec.is_nan() or dec.is_infinite():
            raise ValueError(f"Non-finite decimal value: {val!r}")
        return dec
    raise ValueError(f"Unsupported payload value type: {type(val)}")


def format_polars_decimal(val: Decimal) -> str:
    """Format Decimal into standard string representation."""
    return f"{val:.4f}"


def sha256_canonical(obj: Any) -> str:
    """Generate SHA256 checksum from JSON canonical representation."""
    json_str = json.dumps(obj, sort_keys=True, default=str)
    return hashlib.sha256(json_str.encode("utf-8")).hexdigest()


def strip_vendor_identifier(vendor_name: str, client_salt: str = "") -> str:
    """Client-side SHA-256 vendor stripping so raw vendor names never enter audit store."""
    normalized = f"{client_salt.strip()}::{vendor_name.strip().upper()}".encode("utf-8")
    return "VND_" + hashlib.sha256(normalized).hexdigest()[:16].upper()


def strip_vendor_columns_from_records(
    records: list[dict[str, Any]], client_salt: str = ""
) -> tuple[list[dict[str, Any]], list[str]]:
    """Strip supplier PII columns from raw record dictionaries, replacing with SHA-256 hashes."""
    stripped_cols: set[str] = set()
    cleaned_records: list[dict[str, Any]] = []
    for row in records:
        next_row: dict[str, Any] = {}
        vendor_tokens: list[str] = []
        for k, v in row.items():
            norm_k = str(k).strip().lower().replace(" ", "_")
            if norm_k in VENDOR_PII_COLUMNS:
                stripped_cols.add(str(k))
                if v is not None and str(v).strip():
                    vendor_tokens.append(f"{norm_k}={str(v).strip()}")
            else:
                next_row[k] = v
        if vendor_tokens and "vendor_hash" not in next_row:
            next_row["vendor_hash"] = strip_vendor_identifier("|".join(vendor_tokens), client_salt)
        cleaned_records.append(next_row)
    return cleaned_records, sorted(stripped_cols)


# Tally Prime / SAP / Busy header aliases for the 5 canonical columns. Mirrors
# P1_HEADER_ALIASES in src/utils/columnAliasResolver.ts (kept in sync by
# tests/test_deliverables.py) so the paid engine reads the same files as the sandbox.
P1_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "sku_code": (
        "part_id", "item_code", "sku", "sku_code", "part_no", "part_number", "matnr", "stock_item_code",
        "material_code", "material", "material_no", "item_no", "item_number", "item_id", "product_code",
        "stock_code", "part_code", "code",
    ),
    "item_name": (
        "part_description", "description", "stock_item_name", "material_description", "maktx", "particulars",
        "item_name", "part_name", "material_name", "item_description", "name",
    ),
    "qty_on_hand": (
        "closing_stock_qty", "qty", "closing_balance", "closing_qty", "labst", "quantity_on_hand", "stock_qty",
        "qty_on_hand", "unrestricted_stock", "balance_qty", "closing_stock", "quantity",
    ),
    "unit_cost_inr": (
        "unit_cost_inr", "rate", "std_rate", "standard_rate", "unit_price", "closing_rate", "verpr", "standard_cost",
        "unit_valuation", "cost_rate", "unit_cost", "valuation_rate", "moving_avg_price", "price_inr", "rate_inr", "cost",
    ),
    "last_movement_date": (
        "last_movement_date", "last_issue_date", "last_voucher_date", "last_txn_date", "movement_date", "budat",
        "last_movement", "last_consumption_date", "voucher_date", "posting_date", "last_sale_date",
    ),
}
_ALIAS_TO_CANONICAL = {alias: canon for canon, aliases in P1_HEADER_ALIASES.items() for alias in aliases}


def normalize_header_key(raw: object) -> str:
    """Same rule as normalizeHeaderKey() in the TypeScript resolver."""
    key = str(raw or "").strip().lower().replace("₹", "inr").replace("%", "pct")
    return re.sub(r"[^a-z0-9]+", "_", key).strip("_")


def normalize_5_col_dataframe(df: pl.DataFrame) -> pl.DataFrame:
    """Map Tally / SAP / Busy / canonical headers onto the engine's 5 column names.

    The first matching column wins for each canonical field; extra columns are kept.
    """
    rename_dict: dict[str, str] = {}
    taken = {c for c in df.columns if c in P1_HEADER_ALIASES}
    for col in df.columns:
        if col in P1_HEADER_ALIASES:
            continue
        target = _ALIAS_TO_CANONICAL.get(normalize_header_key(col))
        if target and target not in taken:
            rename_dict[col] = target
            taken.add(target)
    return df.rename(rename_dict) if rename_dict else df


class SanitizedErpRow(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    sku_code: StrictStr = Field(min_length=1, max_length=64)
    item_name: StrictStr = Field(min_length=1, max_length=256)
    qty_on_hand: Decimal
    unit_cost_inr: Decimal
    last_movement_date: date
    is_protected_spare: StrictBool = False


@dataclass(frozen=True)
class SanitizerReport:
    clean_df: pl.DataFrame
    quarantine_df: pl.DataFrame
    raw_input_sha256: str
    clean_output_sha256: str
    reconciled_stock_value_inr: Decimal
    idle_180d_value_inr: Decimal
    shielded_spares_value_inr: Decimal
    rules_applied: tuple[str, ...]


def _safe_parse_decimal_cell(val: object) -> str | None:
    if val is None or isinstance(val, (bool, float)):
        return None
    try:
        dec = parse_strict_decimal(val)
        return str(dec)
    except ValueError:
        return None


def _safe_parse_date_iso(val: object) -> str | None:
    d = parse_indian_erp_date(val)
    return d.isoformat() if d is not None else None


def run_7_rule_erp_sanitizer(
    df: pl.DataFrame,
    audit_as_of: date,
    ghost_stock_threshold_qty: Decimal = Decimal("1000000"),
    protected_spare_skus: Any = DEFAULT_PROTECTED_SPARE_SKUS,
) -> SanitizerReport:
    raw_sha = sha256_canonical(df.to_dicts())

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Rule 1 failed - missing required columns: {missing}")

    for num_col in ("qty_on_hand", "unit_cost_inr"):
        if df.schema[num_col] in (pl.Float32, pl.Float64):
            raise ValueError(f"Float column {num_col!r} rejected; ingest as Utf8/String or Decimal")

    # Strip/hash any supplier PII columns immediately (R6)
    pii_cols_to_drop = [
        c for c in df.columns if c.strip().lower().replace(" ", "_") in VENDOR_PII_COLUMNS
    ]
    if pii_cols_to_drop:
        df = df.drop(pii_cols_to_drop)

    protected_upper = [str(s).strip().upper() for s in protected_spare_skus]

    base = (
        df.with_columns(
            pl.col("sku_code")
            .cast(pl.Utf8)
            .map_elements(strip_owasp_formula_prefix, return_dtype=pl.Utf8)
            .str.to_uppercase()
            .alias("sku_code"),
            pl.col("item_name")
            .cast(pl.Utf8)
            .map_elements(strip_owasp_formula_prefix, return_dtype=pl.Utf8)
            .alias("item_name"),
        )
        # A blank description falls back to the SKU (as the sandbox does) instead of the
        # row being silently dropped, which would understate book value. Blank SKUs are
        # quarantined below (R4), not dropped.
        .with_columns(
            pl.when(pl.col("item_name").is_null() | (pl.col("item_name").str.len_chars() == 0))
            .then(pl.col("sku_code"))
            .otherwise(pl.col("item_name"))
            .alias("item_name")
        )
    )

    typed = base.with_columns(
        pl.col("qty_on_hand")
        .cast(pl.Utf8)
        .map_elements(_safe_parse_decimal_cell, return_dtype=pl.Utf8)
        .cast(pl.Decimal(38, 6), strict=False)
        .alias("qty_on_hand"),
        pl.col("unit_cost_inr")
        .cast(pl.Utf8)
        .map_elements(_safe_parse_decimal_cell, return_dtype=pl.Utf8)
        .cast(pl.Decimal(38, 6), strict=False)
        .alias("unit_cost_inr"),
        pl.col("last_movement_date")
        .cast(pl.Utf8)
        .map_elements(_safe_parse_date_iso, return_dtype=pl.Utf8)
        .str.to_date("%Y-%m-%d", strict=False)
        .alias("last_movement_date"),
        pl.col("sku_code").is_in(protected_upper).alias("is_protected_spare"),
    )

    is_valid_shape = (
        pl.col("sku_code").is_not_null()
        & (pl.col("sku_code").str.len_chars() > 0)
        & pl.col("qty_on_hand").is_not_null()
        & pl.col("unit_cost_inr").is_not_null()
        & pl.col("last_movement_date").is_not_null()
        & (pl.col("unit_cost_inr") >= Decimal("0"))
        & (
            pl.col("is_protected_spare")
            | (
                (pl.col("qty_on_hand") >= Decimal("0"))
                & (pl.col("qty_on_hand") <= ghost_stock_threshold_qty)
            )
        )
    )

    quarantine_df = typed.filter(~is_valid_shape)
    valid_df = typed.filter(is_valid_shape).with_columns(
        pl.when(pl.col("is_protected_spare") & (pl.col("qty_on_hand") < Decimal("0")))
        .then(pl.col("qty_on_hand").abs())
        .otherwise(pl.col("qty_on_hand"))
        .cast(pl.Decimal(38, 6))
        .alias("qty_on_hand")
    )

    dedup_df = valid_df.unique(
        subset=[
            "sku_code",
            "item_name",
            "qty_on_hand",
            "unit_cost_inr",
            "last_movement_date",
            "is_protected_spare",
        ],
        maintain_order=True,
        keep="first",
    )

    clean_df = dedup_df.with_columns(
        (pl.col("qty_on_hand") * pl.col("unit_cost_inr"))
        .cast(pl.Decimal(38, 6))
        .alias("stock_value_inr"),
        ((pl.lit(audit_as_of) - pl.col("last_movement_date")).dt.total_days() > 180).alias(
            "is_dead_stock_180d"
        ),
    )

    for row in clean_df.select(
        ["sku_code", "item_name", "qty_on_hand", "unit_cost_inr", "last_movement_date", "is_protected_spare"]
    ).to_dicts():
        SanitizedErpRow.model_validate(row)

    reconciled_sum = sum(
        (Decimal(str(v)) for v in clean_df["stock_value_inr"].to_list()),
        Decimal("0"),
    )

    idle_sum = sum(
        (
            Decimal(str(v))
            for v in clean_df.filter(pl.col("is_dead_stock_180d") & ~pl.col("is_protected_spare"))[
                "stock_value_inr"
            ].to_list()
        ),
        Decimal("0"),
    )

    shielded_sum = sum(
        (
            Decimal(str(v))
            for v in clean_df.filter(pl.col("is_protected_spare"))["stock_value_inr"].to_list()
        ),
        Decimal("0"),
    )

    rules_applied = (
        "R1_SCHEMA",
        "R2_WHITESPACE_SKU_NORM",
        "R3_NON_NEG_GRN_SP2210",
        "R4_GHOST_STOCK_QUARANTINE",
        "R5_DEDUP",
        "R6_DECIMAL_38_6",
        "R7_DEAD_STOCK_180D_FLAG",
    )

    clean_sha = sha256_canonical(clean_df.to_dicts())

    return SanitizerReport(
        clean_df=clean_df,
        quarantine_df=quarantine_df,
        raw_input_sha256=raw_sha,
        clean_output_sha256=clean_sha,
        reconciled_stock_value_inr=reconciled_sum,
        idle_180d_value_inr=idle_sum,
        shielded_spares_value_inr=shielded_sum,
        rules_applied=rules_applied,
    )


def compute_p1_metrics_decimal(clean_df: pl.DataFrame, audit_as_of: date) -> dict[str, Decimal]:
    """Deterministic Python Decimal P1 & P4 CARO/AS-2 calculations (0 paise drift)."""
    total_book = Decimal("0.00")
    idle_non_spare = Decimal("0.00")
    shielded_spares = Decimal("0.00")
    as2_0_90 = Decimal("0.00")
    as2_91_180 = Decimal("0.00")
    as2_181_365 = Decimal("0.00")
    as2_over_365 = Decimal("0.00")

    for row in clean_df.to_dicts():
        val = Decimal(str(row["stock_value_inr"]))
        total_book += val
        age_days = (audit_as_of - row["last_movement_date"]).days
        if age_days <= 90:
            as2_0_90 += val
        elif age_days <= 180:
            as2_91_180 += val
        elif age_days <= 365:
            as2_181_365 += val
        else:
            as2_over_365 += val

        if row["is_protected_spare"]:
            shielded_spares += val
        elif age_days > 180:
            idle_non_spare += val

    od_interest = idle_non_spare * Decimal("0.115")
    warehouse_space = idle_non_spare * Decimal("0.045")
    insurance = idle_non_spare * Decimal("0.025")
    scrap_damage = idle_non_spare * Decimal("0.035")
    carrying_burn_22_0 = od_interest + warehouse_space + insurance + scrap_damage
    bank_dp_haircut_75 = idle_non_spare * Decimal("0.75")

    return {
        "total_book_value_inr": total_book,
        "idle_180d_non_spare_inr": idle_non_spare,
        "shielded_spares_inr": shielded_spares,
        "as2_0_90_inr": as2_0_90,
        "as2_91_180_inr": as2_91_180,
        "as2_181_365_inr": as2_181_365,
        "as2_over_365_inr": as2_over_365,
        "od_interest_11_5_inr": od_interest,
        "warehouse_space_4_5_inr": warehouse_space,
        "insurance_2_5_inr": insurance,
        "scrap_damage_3_5_inr": scrap_damage,
        "carrying_burn_22_0_inr": carrying_burn_22_0,
        "bank_dp_haircut_75_inr": bank_dp_haircut_75,
    }


class MsmePayableInvoice(BaseModel):
    """P5: Section 43B(h) MSME Payables Ageing invoice model."""

    model_config = ConfigDict(strict=True, extra="forbid")

    invoice_id: StrictStr = Field(min_length=1, max_length=64)
    vendor_hash: StrictStr = Field(min_length=4, max_length=64)
    is_micro_or_small: StrictBool = True
    written_agreement: StrictBool = False
    acceptance_date: date
    payment_date: date | None = None
    amount_inr: Decimal

    @model_validator(mode="before")
    @classmethod
    def coerce_fields(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if "amount_inr" in out:
            out["amount_inr"] = parse_strict_decimal(out["amount_inr"])
        for dk in ("acceptance_date", "payment_date"):
            if dk in out and isinstance(out[dk], str):
                parsed = parse_indian_erp_date(out[dk])
                if parsed is None:
                    raise ValueError(f"Invalid date string for {dk}: {out[dk]!r}")
                out[dk] = parsed
        return out

    @model_validator(mode="after")
    def validate_non_negative(self) -> MsmePayableInvoice:
        if self.amount_inr < Decimal("0"):
            raise ValueError("Section 43B(h) invoice amount_inr cannot be negative")
        return self


def compute_p5_section_43b_h_decimal(
    invoices: list[MsmePayableInvoice],
    fiscal_year_end: date,
) -> dict[str, Decimal | int]:
    """Compute P5 Section 43B(h) statutory MSME disallowance (15d default, 45d written agreement)."""
    total_msme_payables = Decimal("0")
    disallowed_43b_h = Decimal("0")
    compliant_payables = Decimal("0")
    overdue_count = 0

    for inv in invoices:
        if not inv.is_micro_or_small:
            continue
        total_msme_payables += inv.amount_inr
        credit_limit_days = 45 if inv.written_agreement else 15
        effective_settle_date = inv.payment_date or fiscal_year_end
        days_outstanding = (effective_settle_date - inv.acceptance_date).days
        is_overdue_at_fy_end = (
            inv.payment_date is None and (fiscal_year_end - inv.acceptance_date).days > credit_limit_days
        ) or (
            inv.payment_date is not None
            and inv.payment_date > fiscal_year_end
            and days_outstanding > credit_limit_days
        )
        if is_overdue_at_fy_end:
            disallowed_43b_h += inv.amount_inr
            overdue_count += 1
        else:
            compliant_payables += inv.amount_inr

    return {
        "total_msme_payables_inr": total_msme_payables,
        "disallowed_43b_h_inr": disallowed_43b_h,
        "compliant_msme_payables_inr": compliant_payables,
        "overdue_43b_h_invoice_count": overdue_count,
    }


class PokaYokeReleaseGateInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    raw_input_sha256: StrictStr
    clean_output_sha256: StrictStr
    workbook_sheet_count: int
    cfo_brief_present: StrictBool
    sp_2210_shield_verified: StrictBool
    reconciled_stock_value_inr: Decimal
    reported_total_value_inr: Decimal
    delcert_purge_scheduled_utc: datetime
    audit_completed_utc: datetime

    @model_validator(mode="before")
    @classmethod
    def coerce_gate_decimals(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for k in ("reconciled_stock_value_inr", "reported_total_value_inr"):
            if k in out:
                out[k] = parse_strict_decimal(out[k])
        return out

    @model_validator(mode="after")
    def enforce_all_8_gates(self) -> PokaYokeReleaseGateInput:
        failures: list[str] = []

        is_valid_hex = lambda h: len(h) == 64 and all(c in "0123456789abcdefABCDEF" for c in h)
        if not (is_valid_hex(self.raw_input_sha256) and is_valid_hex(self.clean_output_sha256)):
            failures.append("G1_PROVENANCE_HASH_INVALID")

        if self.workbook_sheet_count != 8:
            failures.append("G2_WORKBOOK_SHEET_COUNT_NOT_8")

        if not self.cfo_brief_present:
            failures.append("G3_CFO_BRIEF_MISSING")

        if not self.sp_2210_shield_verified:
            failures.append("G4_SP2210_SHIELD_UNVERIFIED")

        if self.reconciled_stock_value_inr != self.reported_total_value_inr:
            failures.append(
                f"G5_MATH_MISMATCH: ledger={self.reconciled_stock_value_inr} != reported={self.reported_total_value_inr}"
            )

        if self.reconciled_stock_value_inr < Decimal("0"):
            failures.append("G6_NEGATIVE_TOTAL_VALUE")

        purge_utc = (
            self.delcert_purge_scheduled_utc.replace(tzinfo=timezone.utc)
            if self.delcert_purge_scheduled_utc.tzinfo is None
            else self.delcert_purge_scheduled_utc.astimezone(timezone.utc)
        )
        audit_utc = (
            self.audit_completed_utc.replace(tzinfo=timezone.utc)
            if self.audit_completed_utc.tzinfo is None
            else self.audit_completed_utc.astimezone(timezone.utc)
        )

        if purge_utc <= audit_utc:
            failures.append("G7_DELCERT_PURGE_NOT_AFTER_AUDIT")

        if purge_utc > audit_utc + timedelta(days=14):
            failures.append("G8_DELCERT_WINDOW_EXCEEDS_14_DAYS")

        if failures:
            raise ValueError("Poka-Yoke Release Blocked: " + "; ".join(failures))
        return self


@dataclass(frozen=True)
class OperationalystSlaSchedule:
    idempotency_key: str
    intake_utc: datetime
    intake_ist: datetime
    sku_teaser_24h_due_ist: datetime
    diagnostic_48h_due_ist: datetime
    delcert_14d_purge_utc: datetime


def build_op_workflow_schedule(
    plant_code: str,
    raw_input_sha256: str,
    intake_timestamp: datetime,
) -> OperationalystSlaSchedule:
    if intake_timestamp.tzinfo is None:
        raise ValueError("intake_timestamp must be timezone-aware (UTC or Asia/Kolkata)")
    intake_utc = intake_timestamp.astimezone(timezone.utc)
    intake_ist = intake_utc.astimezone(IST)
    idem_key = sha256_canonical({"plant_code": plant_code.strip().upper(), "raw_sha256": raw_input_sha256})
    return OperationalystSlaSchedule(
        idempotency_key=f"OP01_{idem_key}",
        intake_utc=intake_utc,
        intake_ist=intake_ist,
        sku_teaser_24h_due_ist=intake_ist + timedelta(hours=24),
        diagnostic_48h_due_ist=intake_ist + timedelta(hours=48),
        delcert_14d_purge_utc=intake_utc + timedelta(days=14),
    )


class InventoryRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", freeze=True)

    sku: StrictStr
    location_id: StrictStr
    quantity: Decimal
    unit_cost: Decimal
    last_movement_date: StrictStr
    is_active: StrictBool = True


@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    record_count: int
    clean_df: pl.DataFrame
    errors: list[str]
    checksum: str


class ValidationGate:
    """Hardened validation gate for inventory payloads and ERP sanitizer shield."""

    def __init__(self, sp2210_shield: bool = True) -> None:
        self.sp2210_shield = sp2210_shield

    def process(self, records: list[dict[str, object]]) -> ValidationResult:
        errors: list[str] = []
        validated_records: list[dict[str, object]] = []

        for idx, item in enumerate(records):
            try:
                sanitized_item = dict(item)
                if "sku" in sanitized_item:
                    sanitized_item["sku"] = strip_owasp_formula_prefix(sanitized_item["sku"])
                if "location_id" in sanitized_item:
                    sanitized_item["location_id"] = strip_owasp_formula_prefix(sanitized_item["location_id"])
                rec = InventoryRecord.model_validate(sanitized_item)
                if self.sp2210_shield and rec.sku.upper() in DEFAULT_PROTECTED_SPARE_SKUS:
                    if rec.quantity < Decimal("0"):
                        raise ValueError(f"{rec.sku} shield active: negative quantity rejected")
                validated_records.append(
                    {
                        "sku": rec.sku,
                        "location_id": rec.location_id,
                        "quantity": format_polars_decimal(rec.quantity),
                        "unit_cost": format_polars_decimal(rec.unit_cost),
                        "last_movement_date": rec.last_movement_date,
                        "is_active": rec.is_active,
                    }
                )
            except Exception as exc:
                errors.append(f"Record {idx}: {exc}")

        if errors or not validated_records:
            empty_schema = {
                "sku": pl.Utf8,
                "location_id": pl.Utf8,
                "quantity": pl.Utf8,
                "unit_cost": pl.Utf8,
                "last_movement_date": pl.Date,
                "is_active": pl.Boolean,
            }
            clean_df = pl.DataFrame([], schema=empty_schema)
            checksum = hashlib.sha256(b"").hexdigest()
            return ValidationResult(
                is_valid=False,
                record_count=0,
                clean_df=clean_df,
                errors=errors if errors else ["No valid records"],
                checksum=checksum,
            )

        df = pl.DataFrame(validated_records)
        df = df.with_columns(pl.col("last_movement_date").str.to_date())

        canonical_bytes = json.dumps(validated_records, sort_keys=True).encode("utf-8")
        checksum = hashlib.sha256(canonical_bytes).hexdigest()

        return ValidationResult(
            is_valid=True,
            record_count=len(validated_records),
            clean_df=df,
            errors=[],
            checksum=checksum,
        )
