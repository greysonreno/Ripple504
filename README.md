# Crescent HR — Commission Calculator

An **offline Windows desktop tool** for the Crescent HR sales team. Upload a
batch of invoices (CSV), and the calculator works out the commission owed to
each rep on each product, applies a **tier-based commission rate** tied to each
rep's **running fiscal-year sales total**, and exports a branded **Excel
report**. Running totals are remembered between runs so tiers carry across
months.

> Runs entirely on your machine — invoices are never uploaded anywhere.

---

## What it does

1. **Import** a CSV batch of invoices (tolerant header matching — exports from
   most systems work without editing).
2. **Calculate** commission per invoice line. Each rep's tier is determined by
   their cumulative fiscal-year sales; each product has a commission % per tier.
3. **Preview vs. Commit**
   - **Preview** shows the breakdown *without* changing any stored totals.
   - **Commit** updates each rep's running fiscal-year total. Re-importing the
     same batch never double-counts (lines are de-duplicated).
4. **Export** a multi-sheet, branded Excel workbook:
   - *Summary* — commission per rep
   - *By Rep & Product* — commission grouped by rep and product
   - *Detail* — every invoice line with the tier and rate applied
   - *Rep Annual Totals* — running totals and the tier each rep has unlocked

Everything (products, commission percentages, tiers, fiscal year) is editable
in the app under **Settings** — no code changes needed when rates change.

---

## CSV format

Required columns (header names are matched case-insensitively, and many common
aliases are accepted):

| Purpose        | Accepted headers (examples)                                   |
|----------------|---------------------------------------------------------------|
| Invoice date   | `Invoice Date`, `Date`, `Order Date`, `Sale Date`             |
| Sales rep      | `Sales Rep`, `Salesperson`, `Owner`, `Rep`                    |
| Product        | `Product`, `SKU`, `Item`, `Product Name`                      |
| Amount         | `Amount`, `Sale Amount`, `Revenue`, `Total`, `Line Total`     |
| Invoice number | `Invoice #`, `Invoice`, `Inv No` (optional)                   |

- Amounts may include `$`, commas, and `(parentheses)` for negatives.
- Dates accept `YYYY-MM-DD`, `MM/DD/YYYY`, `Jan 5, 2026`, and other common forms.
- The **Product** value is matched to a product's **SKU or name**. Unknown
  products are reported and earn $0 until you add them under Settings.

A ready-to-try file lives at [`sample_data/sample_invoices.csv`](sample_data/sample_invoices.csv),
with an example output at `sample_data/Sample-Commission-Report.xlsx`.

---

## How tiers work

- You define **tiers** by an annual-sales benchmark (e.g. Base $0, Silver
  $100k, Gold $250k, Platinum $500k).
- Each **product** has a commission **% at each tier**.
- A rep's tier is based on their **cumulative fiscal-year sales**. As you commit
  batches, the running total grows and the rep unlocks higher tiers.
- **Tier basis** setting controls the crossing sale:
  - *Conservative* (default): the higher rate applies to sales **after** the
    benchmark is reached.
  - *Generous*: the sale that crosses the benchmark earns the higher rate.

The **fiscal year** start month is configurable (Settings). Totals reset at the
start of each fiscal year automatically because they are bucketed per fiscal
year; you can also reset a year manually on the **Rep Totals** page.

---

## Running from source (any OS, for development)

```bash
python -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py                       # opens a desktop window or your browser
```

Run the tests:

```bash
pip install pytest
python -m pytest -q
```

`python run.py --no-window` runs headless and prints the local URL (useful for
debugging). The app binds only to `127.0.0.1`.

---

## Building the Windows `.exe`

On a Windows machine with Python 3.10+:

```bat
build\build_windows.bat
```

This creates `dist\CrescentCommission\CrescentCommission.exe`. Double-click to
launch. To distribute to other PCs, zip the whole
`dist\CrescentCommission\` folder — no Python install required on the target
machine.

> The native desktop window uses Microsoft Edge **WebView2**, which ships with
> Windows 10/11. If it is ever missing, the app automatically falls back to
> opening in the default browser.

---

## Where data is stored

All configuration and running totals live in a local SQLite database at:

```
%APPDATA%\CrescentHRCommission\commission.db
```

This file *is* your data — back it up to preserve running totals. Delete it to
start fresh.

---

## Branding

The Crescent HR look is defined in two places, easy to update to exact brand
guidelines:

- Colors: CSS tokens at the top of [`app/static/css/styles.css`](app/static/css/styles.css)
  and the matching constants in [`app/core/exporter.py`](app/core/exporter.py)
  (so the Excel report matches).
- Logo: replace [`app/static/img/logo.svg`](app/static/img/logo.svg).
- Company name shown on screens and reports: editable under **Settings**.

---

## Project layout

```
app/
  core/        pure business logic (headless-testable)
    db.py        SQLite persistence (config + running totals + dedupe ledger)
    importer.py  tolerant CSV parsing
    engine.py    fiscal-year + tier commission calculation
    exporter.py  branded Excel workbook
    models.py    data structures
  server.py    Flask app + JSON API (binds to 127.0.0.1 only)
  static/ , templates/   branded web UI
run.py         desktop launcher (server + native window / browser)
build/         PyInstaller spec + Windows build script
tests/         pytest suite for the core logic
sample_data/   example invoices + example report
```
