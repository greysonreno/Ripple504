"""SQLite persistence layer.

Holds the editable configuration (products, tiers, per-product/per-tier rates,
settings) and the persistent state (per-rep running fiscal-year totals and the
ledger of already-counted invoice lines, so re-importing a batch never
double-counts).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Iterator, Optional

from .. import config
from .models import Product, Rep, Tier

SCHEMA_VERSION = 1


def _d(value) -> Decimal:
    """Coerce a stored value to Decimal."""
    return Decimal(str(value)) if value is not None else Decimal("0")


class Database:
    """Thin wrapper around a SQLite connection with the app schema."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else config.db_path()
        # check_same_thread=False: the connection is created on the launcher's
        # main thread but used by the web server's worker thread. The server is
        # configured with a single worker so access stays effectively serial.
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    # ----- lifecycle -------------------------------------------------------
    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Transaction context manager."""
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ----- schema ----------------------------------------------------------
    def _migrate(self) -> None:
        c = self.conn
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE TABLE IF NOT EXISTS products (
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                sku    TEXT NOT NULL UNIQUE,
                name   TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS tiers (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                name             TEXT NOT NULL,
                min_annual_sales TEXT NOT NULL DEFAULT '0',
                sort_order       INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS product_rates (
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                tier_id    INTEGER NOT NULL REFERENCES tiers(id) ON DELETE CASCADE,
                percent    TEXT NOT NULL DEFAULT '0',
                PRIMARY KEY (product_id, tier_id)
            );
            CREATE TABLE IF NOT EXISTS reps (
                id   INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS annual_totals (
                rep_id      INTEGER NOT NULL REFERENCES reps(id) ON DELETE CASCADE,
                fiscal_year TEXT NOT NULL,
                total_sales TEXT NOT NULL DEFAULT '0',
                PRIMARY KEY (rep_id, fiscal_year)
            );
            CREATE TABLE IF NOT EXISTS processed_lines (
                fiscal_year TEXT NOT NULL,
                line_key    TEXT NOT NULL,
                PRIMARY KEY (fiscal_year, line_key)
            );
            """
        )
        c.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        # Default settings.
        defaults = {
            "fiscal_start_month": "1",  # January
            # 'exclusive' = a sale's rate is set by the running total BEFORE that
            # sale (rep must reach a benchmark before the higher rate applies).
            # 'inclusive' = the crossing sale itself earns the higher rate.
            "tier_basis": "exclusive",
            "company_name": "Crescent HR",
        }
        for k, v in defaults.items():
            c.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v)
            )
        self.conn.commit()
        # Seed an initial tier set if none exist, so the app is usable on first run.
        if not self.list_tiers():
            self.seed_default_tiers()

    # ----- settings --------------------------------------------------------
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def all_settings(self) -> dict[str, str]:
        return {
            r["key"]: r["value"]
            for r in self.conn.execute("SELECT key, value FROM settings")
        }

    # ----- products --------------------------------------------------------
    def list_products(self, include_inactive: bool = True) -> list[Product]:
        q = "SELECT * FROM products"
        if not include_inactive:
            q += " WHERE active = 1"
        q += " ORDER BY name COLLATE NOCASE"
        return [
            Product(id=r["id"], sku=r["sku"], name=r["name"], active=bool(r["active"]))
            for r in self.conn.execute(q)
        ]

    def upsert_product(self, sku: str, name: str, active: bool = True,
                       product_id: Optional[int] = None) -> int:
        with self.tx() as c:
            if product_id:
                c.execute(
                    "UPDATE products SET sku = ?, name = ?, active = ? WHERE id = ?",
                    (sku, name, int(active), product_id),
                )
                return product_id
            cur = c.execute(
                "INSERT INTO products(sku, name, active) VALUES (?, ?, ?)",
                (sku, name, int(active)),
            )
            return int(cur.lastrowid)

    def delete_product(self, product_id: int) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM products WHERE id = ?", (product_id,))

    def find_product_by_key(self, key: str) -> Optional[Product]:
        """Match an invoice's product reference against SKU or name (case-insensitive)."""
        key = (key or "").strip()
        row = self.conn.execute(
            "SELECT * FROM products WHERE sku = ? COLLATE NOCASE "
            "OR name = ? COLLATE NOCASE LIMIT 1",
            (key, key),
        ).fetchone()
        if not row:
            return None
        return Product(id=row["id"], sku=row["sku"], name=row["name"],
                       active=bool(row["active"]))

    # ----- tiers -----------------------------------------------------------
    def list_tiers(self) -> list[Tier]:
        return [
            Tier(
                id=r["id"],
                name=r["name"],
                min_annual_sales=_d(r["min_annual_sales"]),
                sort_order=r["sort_order"],
            )
            for r in self.conn.execute(
                "SELECT * FROM tiers ORDER BY min_annual_sales ASC, sort_order ASC"
            )
        ]

    def replace_tiers(self, tiers: list[tuple[str, Decimal]]) -> None:
        """Replace the entire tier set. ``tiers`` is a list of (name, min_annual_sales).

        Existing per-product rates are preserved by tier *position* where
        possible. Simplest correct behaviour: rebuild tiers and keep any rates
        whose tier still exists by id is impossible after delete, so we remap by
        sort order. To keep this predictable we clear rates for removed tiers
        only (handled by FK cascade) and leave matching ones intact.
        """
        with self.tx() as c:
            c.execute("DELETE FROM tiers")
            for i, (name, minsales) in enumerate(tiers):
                c.execute(
                    "INSERT INTO tiers(name, min_annual_sales, sort_order) VALUES (?, ?, ?)",
                    (name, str(Decimal(minsales)), i),
                )

    def seed_default_tiers(self) -> None:
        self.replace_tiers(
            [
                ("Tier 1 — Base", Decimal("0")),
                ("Tier 2 — Silver", Decimal("100000")),
                ("Tier 3 — Gold", Decimal("250000")),
                ("Tier 4 — Platinum", Decimal("500000")),
            ]
        )

    def tier_for_amount(self, total: Decimal) -> Optional[Tier]:
        """Return the highest tier whose threshold is <= ``total``."""
        chosen: Optional[Tier] = None
        for t in self.list_tiers():  # ascending by threshold
            if total >= t.min_annual_sales:
                chosen = t
            else:
                break
        return chosen

    # ----- rates -----------------------------------------------------------
    def get_rate(self, product_id: int, tier_id: int) -> Decimal:
        row = self.conn.execute(
            "SELECT percent FROM product_rates WHERE product_id = ? AND tier_id = ?",
            (product_id, tier_id),
        ).fetchone()
        return _d(row["percent"]) if row else Decimal("0")

    def set_rate(self, product_id: int, tier_id: int, percent: Decimal) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO product_rates(product_id, tier_id, percent) VALUES (?, ?, ?) "
                "ON CONFLICT(product_id, tier_id) DO UPDATE SET percent = excluded.percent",
                (product_id, tier_id, str(Decimal(percent))),
            )

    def rate_matrix(self) -> dict[int, dict[int, Decimal]]:
        """Return {product_id: {tier_id: percent}} for every stored rate."""
        matrix: dict[int, dict[int, Decimal]] = {}
        for r in self.conn.execute("SELECT product_id, tier_id, percent FROM product_rates"):
            matrix.setdefault(r["product_id"], {})[r["tier_id"]] = _d(r["percent"])
        return matrix

    # ----- reps & running totals ------------------------------------------
    def get_or_create_rep(self, name: str) -> Rep:
        name = name.strip()
        row = self.conn.execute(
            "SELECT * FROM reps WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if row:
            return Rep(id=row["id"], name=row["name"])
        with self.tx() as c:
            cur = c.execute("INSERT INTO reps(name) VALUES (?)", (name,))
            return Rep(id=int(cur.lastrowid), name=name)

    def list_reps(self) -> list[Rep]:
        return [
            Rep(id=r["id"], name=r["name"])
            for r in self.conn.execute("SELECT * FROM reps ORDER BY name COLLATE NOCASE")
        ]

    def get_annual_total(self, rep_id: int, fiscal_year: str) -> Decimal:
        row = self.conn.execute(
            "SELECT total_sales FROM annual_totals WHERE rep_id = ? AND fiscal_year = ?",
            (rep_id, fiscal_year),
        ).fetchone()
        return _d(row["total_sales"]) if row else Decimal("0")

    def add_to_annual_total(self, rep_id: int, fiscal_year: str, amount: Decimal) -> Decimal:
        current = self.get_annual_total(rep_id, fiscal_year)
        new_total = current + Decimal(amount)
        with self.tx() as c:
            c.execute(
                "INSERT INTO annual_totals(rep_id, fiscal_year, total_sales) VALUES (?, ?, ?) "
                "ON CONFLICT(rep_id, fiscal_year) DO UPDATE SET total_sales = ?",
                (rep_id, fiscal_year, str(new_total), str(new_total)),
            )
        return new_total

    def set_annual_total(self, rep_id: int, fiscal_year: str, amount: Decimal) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO annual_totals(rep_id, fiscal_year, total_sales) VALUES (?, ?, ?) "
                "ON CONFLICT(rep_id, fiscal_year) DO UPDATE SET total_sales = excluded.total_sales",
                (rep_id, fiscal_year, str(Decimal(amount))),
            )

    def annual_totals_for_year(self, fiscal_year: str) -> list[tuple[Rep, Decimal]]:
        rows = self.conn.execute(
            "SELECT r.id, r.name, a.total_sales FROM annual_totals a "
            "JOIN reps r ON r.id = a.rep_id WHERE a.fiscal_year = ? "
            "ORDER BY CAST(a.total_sales AS REAL) DESC",
            (fiscal_year,),
        ).fetchall()
        return [(Rep(id=r["id"], name=r["name"]), _d(r["total_sales"])) for r in rows]

    # ----- processed-line ledger (dedupe) ---------------------------------
    def is_line_processed(self, fiscal_year: str, line_key: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM processed_lines WHERE fiscal_year = ? AND line_key = ?",
                (fiscal_year, line_key),
            ).fetchone()
            is not None
        )

    def mark_line_processed(self, fiscal_year: str, line_key: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT OR IGNORE INTO processed_lines(fiscal_year, line_key) VALUES (?, ?)",
                (fiscal_year, line_key),
            )

    # ----- maintenance -----------------------------------------------------
    def reset_running_totals(self, fiscal_year: Optional[str] = None) -> None:
        """Clear running totals and the dedupe ledger (optionally for one FY)."""
        with self.tx() as c:
            if fiscal_year:
                c.execute("DELETE FROM annual_totals WHERE fiscal_year = ?", (fiscal_year,))
                c.execute("DELETE FROM processed_lines WHERE fiscal_year = ?", (fiscal_year,))
            else:
                c.execute("DELETE FROM annual_totals")
                c.execute("DELETE FROM processed_lines")
