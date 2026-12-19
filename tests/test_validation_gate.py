from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import polars as pl
import pytest
from zoneinfo import ZoneInfo

from engine.validation_gate import (
    PokaYokeReleaseGateInput,
    SanitizedErpRow,
    build_op_workflow_schedule,
    parse_strict_decimal,
    run_7_rule_erp_sanitizer,
    sha256_canonical,
    strip_vendor_identifier,
)

IST = ZoneInfo("Asia/Kolkata")


def test_parse_strict_decimal():
    assert parse_strict_decimal("1,23,456.78") == Decimal("123456.78")
    assert parse_strict_decimal("  1000.50 ") == Decimal("1000.50")
    assert parse_strict_decimal(500) == Decimal("500")
    assert parse_strict_decimal(Decimal("100.25")) == Decimal("100.25")

    with pytest.raises(ValueError, match="Boolean is not a valid numeric amount"):
        parse_strict_decimal(True)
    with pytest.raises(ValueError, match="Raw float rejected"):
        parse_strict_decimal(10.5)
    with pytest.raises(ValueError, match="Invalid numeric string"):
        parse_strict_decimal("nan")
    with pytest.raises(ValueError, match="Invalid numeric string"):
        parse_strict_decimal("inf")


@pytest.mark.parametrize(
    "raw",
    ["Rs. 2,50,000", "Rs.2,50,000", "Rs 2,50,000", "RS. 2,50,000/-", "₹ 2,50,000", "INR 2,50,000"],
)
def test_parse_strict_decimal_rupee_prefixes(raw):
    # Tally commonly prints "Rs. 2,50,000"; it must parse in full, never fail or shrink to 0.25.
    assert parse_strict_decimal(raw) == Decimal("250000")


@pytest.mark.parametrize("raw", ["2,50,000 Rs", "2,50,000 Rs."])
def test_parse_strict_decimal_rupee_suffixes(raw):
    assert parse_strict_decimal(raw) == Decimal("250000")


@pytest.mark.parametrize("raw", ["Rs..50", "Rs.", "Rs"])
def test_parse_strict_decimal_rejects_malformed_rupee_amounts(raw):
    # A doubled separator is a typo, not 0.50; it must be rejected (and quarantined upstream).
    with pytest.raises(ValueError):
        parse_strict_decimal(raw)


def test_vendor_stripping():
    v1 = strip_vendor_identifier(" Acme Corp ", client_salt="test_salt")
    v2 = strip_vendor_identifier("ACME CORP", client_salt="test_salt")
    assert v1.startswith("VND_")
    assert len(v1) == 20
    assert v1 == v2


def test_7_rule_erp_sanitizer_and_sp2210_shield():
    data = {
        "sku_code": ["SKU-001", "SP-2210", "SKU-002", "GHOST-001"],
        "item_name": ["Widget A", "Protected Spare Part", "Widget B", "Ghost Inventory"],
        "qty_on_hand": ["1,000", "-50", "200", "2,000,000"],
        "unit_cost_inr": ["500.00", "1,500.00", "250.00", "100.00"],
        "last_movement_date": ["2026-01-01", "2025-05-01", "2026-10-01", "2026-01-01"],
    }
    df = pl.DataFrame(data)
    audit_date = date(2026, 12, 1)
    report = run_7_rule_erp_sanitizer(df, audit_as_of=audit_date)

    assert len(report.clean_df) == 3
    assert len(report.quarantine_df) == 1
    assert report.shielded_spares_value_inr == Decimal("75000.00")
    assert "R3_NON_NEG_GRN_SP2210" in report.rules_applied


def test_poka_yoke_release_gate_g1_to_g8():
    valid_hash = "a" * 64
    now_utc = datetime.now(timezone.utc)
    purge_utc = now_utc + timedelta(days=7)

    gate_ok = PokaYokeReleaseGateInput(
        raw_input_sha256=valid_hash,
        clean_output_sha256=valid_hash,
        workbook_sheet_count=8,
        cfo_brief_present=True,
        sp_2210_shield_verified=True,
        reconciled_stock_value_inr=Decimal("1000.00"),
        reported_total_value_inr=Decimal("1000.00"),
        delcert_purge_scheduled_utc=purge_utc,
        audit_completed_utc=now_utc,
    )
    assert gate_ok.workbook_sheet_count == 8

    # Test G2 failure
    with pytest.raises(ValueError, match="G2_WORKBOOK_SHEET_COUNT_NOT_8"):
        PokaYokeReleaseGateInput(
            raw_input_sha256=valid_hash,
            clean_output_sha256=valid_hash,
            workbook_sheet_count=7,
            cfo_brief_present=True,
            sp_2210_shield_verified=True,
            reconciled_stock_value_inr=Decimal("1000.00"),
            reported_total_value_inr=Decimal("1000.00"),
            delcert_purge_scheduled_utc=purge_utc,
            audit_completed_utc=now_utc,
        )


def test_ist_utc_schedule_alignment():
    intake = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    schedule = build_op_workflow_schedule("PLANT-01", "b" * 64, intake)

    assert schedule.intake_utc == intake
    assert schedule.intake_ist == intake.astimezone(IST)
    assert schedule.sku_teaser_24h_due_ist == schedule.intake_ist + timedelta(hours=24)
    assert schedule.diagnostic_48h_due_ist == schedule.intake_ist + timedelta(hours=48)
    assert schedule.delcert_14d_purge_utc == intake + timedelta(days=14)


@pytest.mark.parametrize("raw", ["250000 Rs/-", "2,50,000 Rs./-"])
def test_parse_strict_decimal_rupee_suffix_with_paise_slash(raw):
    assert parse_strict_decimal(raw) == Decimal("250000")


@pytest.mark.parametrize("raw", ["(250000 Rs)", "(Rs. 2,50,000)", "(2,50,000)"])
def test_parse_strict_decimal_bracketed_negative_rupee_amounts(raw):
    assert parse_strict_decimal(raw) == Decimal("-250000")


@pytest.mark.parametrize("raw", ["₹(250000)", "INR (250000)", "(250000 Rs)"])
def test_parse_strict_decimal_currency_outside_or_inside_brackets(raw):
    assert parse_strict_decimal(raw) == Decimal("-250000")


@pytest.mark.parametrize("raw", ["250000/- Rs", "250000/- INR", "250000 Rs/-"])
def test_parse_strict_decimal_slash_and_currency_suffix_in_either_order(raw):
    assert parse_strict_decimal(raw) == Decimal("250000")
