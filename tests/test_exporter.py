from datetime import date
from decimal import Decimal

from openpyxl import load_workbook

from app.core.engine import CommissionEngine
from app.core.exporter import build_xlsx_bytes
from app.core.models import InvoiceLine


def test_workbook_has_expected_sheets(seeded_db):
    eng = CommissionEngine(seeded_db)
    lines = [
        InvoiceLine("1", date(2026, 1, 1), "Rep A", "HCM-CORE", Decimal("1000"), 1),
        InvoiceLine("2", date(2026, 1, 2), "Rep B", "PAYROLL-PLUS", Decimal("2000"), 2),
    ]
    report = eng.calculate(lines, commit=True)
    data = build_xlsx_bytes(report, seeded_db)
    assert data[:2] == b"PK"  # xlsx is a zip

    import io
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Summary", "By Rep & Product", "Detail", "Rep Annual Totals"]
    # Detail sheet should contain one row per invoice line plus headers.
    detail = wb["Detail"]
    values = [c.value for col in detail.iter_cols(values_only=False) for c in col]
    assert "Rep A" in values and "Rep B" in values
