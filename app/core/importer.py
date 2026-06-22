"""Parse uploaded invoice CSV files into :class:`InvoiceLine` objects.

The importer is intentionally tolerant: headers are matched case-insensitively
and several common aliases are accepted, so reps can export from different
systems without hand-editing column names.

Expected columns (aliases in parentheses):
    invoice_number   (invoice, invoice no, invoice #, inv)
    invoice_date     (date, sale date, order date)
    rep              (sales rep, salesperson, sales person, rep name, owner)
    product          (sku, product name, item, item name)
    amount           (sale amount, revenue, total, line total, price)
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Iterable

from .models import InvoiceLine

# Canonical field -> set of accepted lower-cased header aliases.
HEADER_ALIASES: dict[str, set[str]] = {
    "invoice_number": {"invoice_number", "invoice", "invoice no", "invoice no.",
                        "invoice #", "invoice#", "inv", "inv no", "invoice number",
                        "doc number", "document number"},
    "invoice_date": {"invoice_date", "date", "invoice date", "sale date",
                     "order date", "transaction date", "posted date"},
    "rep": {"rep", "sales rep", "salesrep", "salesperson", "sales person",
            "rep name", "owner", "account owner", "sales representative"},
    "product": {"product", "sku", "product name", "item", "item name",
                "product/sku", "product code", "description"},
    "amount": {"amount", "sale amount", "revenue", "total", "line total",
               "line amount", "price", "extended price", "net amount", "sales"},
}

DATE_FORMATS = (
    "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%m-%d-%Y",
    "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%m/%d/%Y %H:%M",
)


class ImportError_(Exception):
    """Raised when a CSV cannot be parsed at all (e.g. missing required columns)."""


def _normalize_header(h: str) -> str:
    return (h or "").strip().lower().lstrip("﻿")


def _map_columns(fieldnames: list[str]) -> dict[str, str]:
    """Map canonical field names to the actual header present in the file."""
    mapping: dict[str, str] = {}
    normalized = {_normalize_header(f): f for f in fieldnames if f is not None}
    for canonical, aliases in HEADER_ALIASES.items():
        for norm, original in normalized.items():
            if norm in aliases:
                mapping[canonical] = original
                break
    return mapping


def _parse_date(raw: str) -> date:
    raw = (raw or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date '{raw}'")


def _parse_amount(raw: str) -> Decimal:
    raw = (raw or "").strip()
    # Strip currency symbols, thousands separators, and wrap parentheses (negatives).
    neg = raw.startswith("(") and raw.endswith(")")
    cleaned = raw.strip("()").replace("$", "").replace(",", "").replace(" ", "")
    if cleaned == "":
        raise ValueError("empty amount")
    try:
        val = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"invalid amount '{raw}'") from exc
    return -val if neg else val


def parse_csv(text: str) -> tuple[list[InvoiceLine], list[str]]:
    """Parse CSV text into invoice lines.

    Returns ``(lines, warnings)``. Rows that cannot be parsed are skipped and a
    human-readable warning is added. Raises :class:`ImportError_` only when the
    file structure is unusable (no rows or required columns missing).
    """
    warnings: list[str] = []
    # Sniff delimiter; default to comma.
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise ImportError_("The file appears to be empty.")

    mapping = _map_columns(list(reader.fieldnames))
    required = ["invoice_date", "rep", "product", "amount"]
    missing = [f for f in required if f not in mapping]
    if missing:
        raise ImportError_(
            "Could not find required column(s): "
            + ", ".join(missing)
            + ". Found headers: "
            + ", ".join(h for h in reader.fieldnames if h)
        )

    lines: list[InvoiceLine] = []
    for i, row in enumerate(reader, start=2):  # row 1 is the header
        try:
            invoice_no = (
                (row.get(mapping["invoice_number"]) if "invoice_number" in mapping else "")
                or ""
            ).strip()
            d = _parse_date(row.get(mapping["invoice_date"], ""))
            rep = (row.get(mapping["rep"]) or "").strip()
            product = (row.get(mapping["product"]) or "").strip()
            amount = _parse_amount(row.get(mapping["amount"], ""))
        except ValueError as exc:
            warnings.append(f"Row {i} skipped: {exc}.")
            continue
        if not rep:
            warnings.append(f"Row {i} skipped: missing sales rep.")
            continue
        if not product:
            warnings.append(f"Row {i} skipped: missing product.")
            continue
        lines.append(
            InvoiceLine(
                invoice_number=invoice_no or f"(row {i})",
                invoice_date=d,
                rep_name=rep,
                product_key=product,
                amount=amount,
                source_row=i,
            )
        )

    if not lines and not warnings:
        raise ImportError_("No data rows found in the file.")
    return lines, warnings


def parse_csv_bytes(data: bytes) -> tuple[list[InvoiceLine], list[str]]:
    """Decode bytes (handling a UTF-8 BOM) and parse."""
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return parse_csv(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    raise ImportError_("Could not decode the file; please save it as UTF-8 CSV.")
