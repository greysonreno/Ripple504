"""Pytest fixtures: an isolated, temporary database per test."""
import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

# Make the project root importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import Database  # noqa: E402


@pytest.fixture()
def db(tmp_path) -> Database:
    os.environ["CRESCENT_DATA_DIR"] = str(tmp_path)
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


@pytest.fixture()
def seeded_db(db) -> Database:
    """A database with a couple of products and rates wired to the default tiers."""
    tiers = db.list_tiers()  # Tier 1..4 (0 / 100k / 250k / 500k)
    # Product A: rises 5% -> 7% -> 9% -> 11% across tiers.
    pa = db.upsert_product("HCM-CORE", "HCM Core Platform")
    for rate, t in zip([Decimal("5"), Decimal("7"), Decimal("9"), Decimal("11")], tiers):
        db.set_rate(pa, t.id, rate)
    # Product B: flat 10% at every tier.
    pb = db.upsert_product("PAYROLL-PLUS", "Payroll Plus")
    for t in tiers:
        db.set_rate(pb, t.id, Decimal("10"))
    return db
