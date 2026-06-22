"""Generate the branded Excel commission report from a CalculationReport.

Produces a workbook with four sheets:
    1. Summary           — commission per rep (totals)
    2. By Rep & Product  — commission grouped by rep then product
    3. Detail            — every invoice line with the rate applied
    4. Rep Annual Totals — running fiscal-year sales and current tier per rep
"""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .. import __app_name__, __version__
from .db import Database
from .models import CalculationReport

# Crescent HR brand palette (kept in sync with the web UI).
NAVY = "0B2A4A"      # primary deep navy
GOLD = "C9A24B"      # crescent gold accent
NAVY_LIGHT = "1C4E80"
ZEBRA = "F4F6FA"
WHITE = "FFFFFF"

_thin = Side(style="thin", color="D9DEE7")
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
MONEY = '#,##0.00;[Red](#,##0.00)'
PCT = '0.00"%"'


def _f(value: Decimal) -> float:
    return float(value)


class _SheetWriter:
    """Helper to write a titled, branded sheet."""

    def __init__(self, ws, title: str, subtitle: str):
        self.ws = ws
        self.row = 1
        ws.sheet_view.showGridLines = False
        # Brand band.
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=8)
        cell = ws.cell(row=1, column=1, value=f"  {title}")
        cell.font = Font(name="Calibri", size=16, bold=True, color=WHITE)
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(vertical="center", horizontal="left")
        ws.row_dimensions[1].height = 32
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=8)
        sub = ws.cell(row=2, column=1, value=f"  {subtitle}")
        sub.font = Font(name="Calibri", size=10, italic=True, color=NAVY_LIGHT)
        self.row = 4

    def header(self, columns: list[str]) -> None:
        for c, name in enumerate(columns, start=1):
            cell = self.ws.cell(row=self.row, column=c, value=name)
            cell.font = Font(bold=True, color=WHITE)
            cell.fill = PatternFill("solid", fgColor=NAVY_LIGHT)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = BORDER
        self.ws.row_dimensions[self.row].height = 22
        self.row += 1

    def write_row(self, values: list, formats: list[str] | None = None,
                  bold: bool = False, zebra_index: int = 0) -> None:
        for c, val in enumerate(values, start=1):
            cell = self.ws.cell(row=self.row, column=c, value=val)
            cell.border = BORDER
            if bold:
                cell.font = Font(bold=True)
            if zebra_index % 2 == 1 and not bold:
                cell.fill = PatternFill("solid", fgColor=ZEBRA)
            if bold:
                cell.fill = PatternFill("solid", fgColor="EAF0F7")
            if formats and c <= len(formats) and formats[c - 1]:
                cell.number_format = formats[c - 1]
                cell.alignment = Alignment(horizontal="right")
        self.row += 1

    def autosize(self, widths: list[int]) -> None:
        for i, w in enumerate(widths, start=1):
            self.ws.column_dimensions[get_column_letter(i)].width = w


def build_workbook(report: CalculationReport, db: Database) -> Workbook:
    company = db.get_setting("company_name", "Crescent HR")
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    fy = report.fiscal_year_label or "(n/a)"
    wb = Workbook()

    # ---- Sheet 1: Summary (per rep) --------------------------------------
    ws = wb.active
    ws.title = "Summary"
    sw = _SheetWriter(ws, f"{company} — Commission Summary",
                      f"Fiscal year {fy} · Generated {generated}")
    per_rep_sales: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    per_rep_comm: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for r in report.results:
        per_rep_sales[r.line.rep_name] += r.line.amount
        per_rep_comm[r.line.rep_name] += r.commission
    sw.header(["Sales Rep", "Sales in Batch", "Commission Owed"])
    grand_sales = Decimal("0")
    grand_comm = Decimal("0")
    for i, rep in enumerate(sorted(per_rep_sales, key=lambda k: per_rep_comm[k], reverse=True)):
        sw.write_row([rep, _f(per_rep_sales[rep]), _f(per_rep_comm[rep])],
                     formats=[None, MONEY, MONEY], zebra_index=i)
        grand_sales += per_rep_sales[rep]
        grand_comm += per_rep_comm[rep]
    sw.write_row(["TOTAL", _f(grand_sales), _f(grand_comm)],
                 formats=[None, MONEY, MONEY], bold=True)
    sw.autosize([28, 18, 18])

    # ---- Sheet 2: By Rep & Product ---------------------------------------
    ws2 = wb.create_sheet("By Rep & Product")
    sw2 = _SheetWriter(ws2, f"{company} — Commission by Rep & Product",
                       f"Fiscal year {fy} · Generated {generated}")
    sw2.header(["Sales Rep", "Product", "SKU", "Sales", "Commission"])
    grouped: dict[tuple[str, str, str], list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for r in report.results:
        pname = r.product.name if r.product else f"{r.line.product_key} (unknown)"
        psku = r.product.sku if r.product else ""
        g = grouped[(r.line.rep_name, pname, psku)]
        g[0] += r.line.amount
        g[1] += r.commission
    i = 0
    for (rep, pname, psku) in sorted(grouped):
        sales, comm = grouped[(rep, pname, psku)]
        sw2.write_row([rep, pname, psku, _f(sales), _f(comm)],
                      formats=[None, None, None, MONEY, MONEY], zebra_index=i)
        i += 1
    sw2.autosize([26, 30, 16, 16, 16])

    # ---- Sheet 3: Detail (every line) ------------------------------------
    ws3 = wb.create_sheet("Detail")
    sw3 = _SheetWriter(ws3, f"{company} — Commission Detail",
                       f"Fiscal year {fy} · Generated {generated}")
    sw3.header(["Date", "Invoice", "Sales Rep", "Product", "Amount",
                "Tier Applied", "Rate", "Commission", "Notes"])
    for i, r in enumerate(report.results):
        pname = r.product.name if r.product else f"{r.line.product_key} (unknown)"
        sw3.write_row(
            [
                r.line.invoice_date.isoformat(),
                r.line.invoice_number,
                r.line.rep_name,
                pname,
                _f(r.line.amount),
                r.tier_name,
                _f(r.rate_percent),
                _f(r.commission),
                r.note,
            ],
            formats=[None, None, None, None, MONEY, None, PCT, MONEY, None],
            zebra_index=i,
        )
    sw3.autosize([12, 16, 22, 26, 14, 18, 10, 14, 40])

    # ---- Sheet 4: Rep Annual Totals --------------------------------------
    ws4 = wb.create_sheet("Rep Annual Totals")
    sw4 = _SheetWriter(ws4, f"{company} — Rep Annual Totals",
                       f"Fiscal year {fy} · Running totals after this report")
    sw4.header(["Sales Rep", "Annual Sales (FY)", "Current Tier", "Next Tier At"])
    tiers = db.list_tiers()
    for i, (rep, total) in enumerate(db.annual_totals_for_year(fy)):
        cur = db.tier_for_amount(total)
        cur_name = cur.name if cur else "(none)"
        nxt = next((t for t in tiers if t.min_annual_sales > total), None)
        nxt_at = _f(nxt.min_annual_sales) if nxt else None
        sw4.write_row([rep.name, _f(total), cur_name, nxt_at],
                      formats=[None, MONEY, None, MONEY], zebra_index=i)
    sw4.autosize([28, 20, 22, 18])

    # Footer note on the summary sheet.
    note_row = sw.row + 1
    note = ws.cell(row=note_row, column=1,
                   value=f"Generated by {__app_name__} v{__version__}. "
                         f"{'Running totals were UPDATED.' if report.committed else 'PREVIEW only — running totals NOT changed.'}")
    note.font = Font(size=9, italic=True, color="7A8699")
    return wb


def build_xlsx_bytes(report: CalculationReport, db: Database) -> bytes:
    wb = build_workbook(report, db)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
