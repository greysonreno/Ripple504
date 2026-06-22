"""The commission calculation engine.

Ties together the database (config + running totals) and a batch of imported
invoice lines to produce per-line commission results.

Key business rules
------------------
* **Fiscal year** — each sale belongs to the fiscal year that contains its
  invoice date, where the year starts on the configured ``fiscal_start_month``.
  The label is the calendar year in which the fiscal year *begins*
  (e.g. with a July start, ``2025-08-01`` and ``2026-03-01`` are both "FY2025").
* **Tier** — a rep's tier is determined by their cumulative fiscal-year sales.
  Lines are processed in invoice-date order so the running total grows
  correctly through the batch.
* **tier_basis** setting:
    - ``exclusive`` (default): the rate for a line is based on the running total
      *before* that line is added (rep must reach a benchmark before the higher
      rate kicks in).
    - ``inclusive``: the rate is based on the running total *including* the line
      (the crossing sale itself earns the higher rate).
* Commission = ``amount * rate%`` rounded to the cent.
* **No double counting** — when a batch is *committed*, each line is recorded in
  a ledger keyed by fiscal year; re-committing the same line is skipped.
"""
from __future__ import annotations

import hashlib
from decimal import ROUND_HALF_UP, Decimal

from .db import Database
from .models import CalculationReport, CommissionResult, InvoiceLine

CENTS = Decimal("0.01")


def fiscal_year_label(invoice_date, fiscal_start_month: int) -> str:
    """Return the fiscal-year label (e.g. ``"FY2025"``) for an invoice date."""
    fiscal_start_month = max(1, min(12, int(fiscal_start_month)))
    start_year = invoice_date.year if invoice_date.month >= fiscal_start_month else invoice_date.year - 1
    return f"FY{start_year}"


def line_key(line: InvoiceLine) -> str:
    """Stable identity for a line, used to prevent double-counting on re-import."""
    raw = "|".join(
        [
            line.invoice_number.strip().lower(),
            line.rep_name.strip().lower(),
            line.product_key.strip().lower(),
            line.invoice_date.isoformat(),
            str(line.amount),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _round(value: Decimal) -> Decimal:
    return value.quantize(CENTS, rounding=ROUND_HALF_UP)


class CommissionEngine:
    """Calculates commissions for a batch of invoice lines."""

    def __init__(self, db: Database):
        self.db = db
        self.fiscal_start_month = int(db.get_setting("fiscal_start_month", "1"))
        self.tier_basis = db.get_setting("tier_basis", "exclusive")

    def calculate(self, lines: list[InvoiceLine], commit: bool) -> CalculationReport:
        """Compute commissions for ``lines``.

        When ``commit`` is True the running fiscal-year totals are updated and
        each counted line is recorded so it is never counted twice. When False,
        the calculation is a pure preview that starts from the current stored
        totals but writes nothing.
        """
        if not lines:
            return CalculationReport(fiscal_year_label="", results=[],
                                     warnings=["No invoice lines to calculate."])

        # Process strictly in date order (then by row) so running totals build up
        # in the real-world sequence of sales.
        ordered = sorted(lines, key=lambda ln: (ln.invoice_date, ln.source_row))

        # Determine the fiscal year(s) represented. We support a batch spanning a
        # single fiscal year cleanly; if multiple appear we still handle each line
        # against its own FY total, and report the dominant label.
        labels = [fiscal_year_label(ln.invoice_date, self.fiscal_start_month) for ln in ordered]
        primary_label = max(set(labels), key=labels.count)
        report = CalculationReport(fiscal_year_label=primary_label, committed=commit)
        if len(set(labels)) > 1:
            report.warnings.append(
                "Invoices span multiple fiscal years; each line is counted "
                "against its own fiscal year."
            )

        # In-memory running totals per (rep_id, fiscal_year), seeded from storage
        # so a preview reflects what reps have already accumulated this year.
        running: dict[tuple[int, str], Decimal] = {}

        for ln, fy in zip(ordered, labels):
            rep = self.db.get_or_create_rep(ln.rep_name)
            key = (rep.id, fy)
            if key not in running:
                running[key] = self.db.get_annual_total(rep.id, fy)

            # Skip already-counted lines (only relevant when committing, but we
            # also flag them in previews so the user understands the report).
            lkey = line_key(ln)
            already = self.db.is_line_processed(fy, lkey)

            before = running[key]
            after = before + ln.amount

            # Choose the basis amount for tier determination.
            basis_total = before if self.tier_basis == "exclusive" else after
            tier = self.db.tier_for_amount(basis_total)
            tier_name = tier.name if tier else "(no tier configured)"

            product = self.db.find_product_by_key(ln.product_key)
            note = ""
            if product is None:
                rate = Decimal("0")
                note = "Unknown product — set up in Products to earn commission."
            elif tier is None:
                rate = Decimal("0")
                note = "No tiers configured."
            else:
                rate = self.db.get_rate(product.id, tier.id)

            if already:
                note = (note + " " if note else "") + "Already counted in a prior import (skipped from totals)."

            commission = _round(ln.amount * rate / Decimal("100"))

            report.results.append(
                CommissionResult(
                    line=ln,
                    product=product,
                    tier_name=tier_name,
                    rate_percent=rate,
                    commission=commission,
                    running_total_before=before,
                    running_total_after=after,
                    note=note.strip(),
                )
            )

            # Only advance the running total (and persist) for not-yet-counted lines.
            if not already:
                running[key] = after
                if commit:
                    self.db.add_to_annual_total(rep.id, fy, ln.amount)
                    self.db.mark_line_processed(fy, lkey)

        return report
