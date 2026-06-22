from datetime import date
from decimal import Decimal

import pytest

from app.core.importer import ImportError_, parse_csv


def test_parses_standard_csv():
    text = (
        "Invoice #,Invoice Date,Sales Rep,Product,Sale Amount\n"
        'INV-1,2026-01-08,Jordan Avery,HCM-CORE,"$45,000.00"\n'
        "INV-2,01/15/2026,Morgan Lee,PAYROLL-PLUS,22500\n"
    )
    lines, warnings = parse_csv(text)
    assert len(lines) == 2
    assert warnings == []
    assert lines[0].rep_name == "Jordan Avery"
    assert lines[0].amount == Decimal("45000.00")
    assert lines[0].invoice_date == date(2026, 1, 8)
    assert lines[1].invoice_date == date(2026, 1, 15)


def test_header_aliases_and_negatives():
    text = (
        "date,salesperson,sku,revenue\n"
        "2026-03-01,A Rep,X,(1000.50)\n"
    )
    lines, _ = parse_csv(text)
    assert lines[0].amount == Decimal("-1000.50")
    assert lines[0].invoice_number.startswith("(row")


def test_missing_required_column_raises():
    with pytest.raises(ImportError_):
        parse_csv("foo,bar\n1,2\n")


def test_bad_rows_are_skipped_with_warning():
    text = (
        "date,rep,product,amount\n"
        "not-a-date,Rep,P,100\n"
        "2026-01-01,,P,100\n"
        "2026-01-01,Rep,P,abc\n"
        "2026-01-01,Rep,P,100\n"
    )
    lines, warnings = parse_csv(text)
    assert len(lines) == 1
    assert len(warnings) == 3
