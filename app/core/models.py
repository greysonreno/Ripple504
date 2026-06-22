"""Plain data structures used across the core package.

Monetary values use :class:`decimal.Decimal` to avoid floating-point rounding
errors in money math. Percentages are stored as Decimals representing whole
percent (e.g. ``Decimal("5.5")`` means 5.5%).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional


@dataclass
class Product:
    """A sellable product/SKU and its commission configuration."""

    id: Optional[int]
    sku: str
    name: str
    active: bool = True


@dataclass
class Tier:
    """A commission tier, unlocked once a rep's annual sales reach a threshold.

    ``min_annual_sales`` is the inclusive lower bound of cumulative fiscal-year
    sales (in dollars) at which this tier becomes active. The lowest tier
    should have ``min_annual_sales == 0``.
    """

    id: Optional[int]
    name: str
    min_annual_sales: Decimal
    sort_order: int = 0


@dataclass
class Rep:
    """A sales representative."""

    id: Optional[int]
    name: str


@dataclass
class InvoiceLine:
    """A single product line from an imported invoice."""

    invoice_number: str
    invoice_date: date
    rep_name: str
    product_key: str  # SKU or product name as it appears in the CSV
    amount: Decimal  # line sale amount (revenue) in dollars
    source_row: int = 0  # 1-based row number in the source CSV (for error reporting)


@dataclass
class CommissionResult:
    """The computed commission for one invoice line."""

    line: InvoiceLine
    product: Optional[Product]
    tier_name: str
    rate_percent: Decimal
    commission: Decimal
    running_total_before: Decimal
    running_total_after: Decimal
    note: str = ""  # e.g. "unknown product", "duplicate skipped"


@dataclass
class CalculationReport:
    """The full result of calculating commissions for a batch of invoice lines."""

    fiscal_year_label: str
    results: list[CommissionResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    committed: bool = False
