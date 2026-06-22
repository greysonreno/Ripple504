from datetime import date
from decimal import Decimal

from app.core.engine import CommissionEngine, fiscal_year_label
from app.core.importer import parse_csv
from app.core.models import InvoiceLine


def _line(inv, d, rep, prod, amt, row=0):
    return InvoiceLine(inv, d, rep, prod, Decimal(amt), row)


def test_fiscal_year_label_calendar():
    assert fiscal_year_label(date(2026, 3, 1), 1) == "FY2026"
    assert fiscal_year_label(date(2026, 12, 31), 1) == "FY2026"


def test_fiscal_year_label_july_start():
    # July start: March 2026 belongs to FY that began July 2025.
    assert fiscal_year_label(date(2026, 3, 1), 7) == "FY2025"
    assert fiscal_year_label(date(2026, 6, 30), 7) == "FY2025"
    assert fiscal_year_label(date(2026, 7, 1), 7) == "FY2026"
    assert fiscal_year_label(date(2026, 8, 1), 7) == "FY2026"


def test_basic_commission_single_tier(seeded_db):
    eng = CommissionEngine(seeded_db)
    lines = [_line("1", date(2026, 1, 1), "Rep A", "HCM-CORE", "1000")]
    report = eng.calculate(lines, commit=False)
    r = report.results[0]
    # Tier 1 rate for HCM-CORE is 5%.
    assert r.rate_percent == Decimal("5")
    assert r.commission == Decimal("50.00")
    assert r.tier_name.startswith("Tier 1")


def test_tier_promotion_within_batch_exclusive(seeded_db):
    """Exclusive basis: rate set by total BEFORE the line.

    First sale of 120k is at Tier 1 (5%) because the rep started at 0.
    The next sale is at Tier 2 (7%) because cumulative is now 120k (>=100k).
    """
    eng = CommissionEngine(seeded_db)
    lines = [
        _line("1", date(2026, 1, 1), "Rep A", "HCM-CORE", "120000", 1),
        _line("2", date(2026, 1, 2), "Rep A", "HCM-CORE", "1000", 2),
    ]
    report = eng.calculate(lines, commit=False)
    assert report.results[0].rate_percent == Decimal("5")   # before=0 -> Tier1
    assert report.results[1].rate_percent == Decimal("7")   # before=120k -> Tier2
    assert report.results[1].commission == Decimal("70.00")


def test_tier_promotion_inclusive(seeded_db):
    seeded_db.set_setting("tier_basis", "inclusive")
    eng = CommissionEngine(seeded_db)
    lines = [_line("1", date(2026, 1, 1), "Rep A", "HCM-CORE", "120000", 1)]
    report = eng.calculate(lines, commit=False)
    # Inclusive: after=120k -> Tier 2 (7%).
    assert report.results[0].rate_percent == Decimal("7")


def test_commit_persists_running_total_and_dedupes(seeded_db):
    eng = CommissionEngine(seeded_db)
    lines = [_line("1", date(2026, 1, 1), "Rep A", "PAYROLL-PLUS", "5000")]
    eng.calculate(lines, commit=True)
    rep = seeded_db.get_or_create_rep("Rep A")
    assert seeded_db.get_annual_total(rep.id, "FY2026") == Decimal("5000")

    # Re-importing the exact same batch must NOT double count.
    report2 = eng.calculate(lines, commit=True)
    assert seeded_db.get_annual_total(rep.id, "FY2026") == Decimal("5000")
    assert "Already counted" in report2.results[0].note


def test_preview_does_not_persist(seeded_db):
    eng = CommissionEngine(seeded_db)
    lines = [_line("1", date(2026, 1, 1), "Rep A", "PAYROLL-PLUS", "5000")]
    eng.calculate(lines, commit=False)
    rep = seeded_db.get_or_create_rep("Rep A")
    assert seeded_db.get_annual_total(rep.id, "FY2026") == Decimal("0")


def test_running_total_carries_across_batches(seeded_db):
    """Prior committed sales push later batches into higher tiers."""
    eng = CommissionEngine(seeded_db)
    # First batch: commit 120k so rep is now in Tier 2.
    eng.calculate([_line("1", date(2026, 1, 1), "Rep A", "HCM-CORE", "120000")], commit=True)
    # Second batch (a later month): should start at Tier 2 (7%).
    report = eng.calculate([_line("2", date(2026, 2, 1), "Rep A", "HCM-CORE", "1000")], commit=False)
    assert report.results[0].rate_percent == Decimal("7")


def test_unknown_product_zero_commission(seeded_db):
    eng = CommissionEngine(seeded_db)
    report = eng.calculate([_line("1", date(2026, 1, 1), "Rep A", "NOPE", "1000")], commit=False)
    assert report.results[0].commission == Decimal("0.00")
    assert "Unknown product" in report.results[0].note


def test_sample_csv_end_to_end(seeded_db):
    import pathlib
    csv_path = pathlib.Path(__file__).resolve().parents[1] / "sample_data" / "sample_invoices.csv"
    lines, warnings = parse_csv(csv_path.read_text())
    assert warnings == []
    eng = CommissionEngine(seeded_db)
    report = eng.calculate(lines, commit=True)
    assert len(report.results) == len(lines)
    # Everyone in the sample should have some commission on known products.
    total = sum(r.commission for r in report.results)
    assert total > 0
