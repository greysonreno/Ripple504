"""Flask application exposing the calculator as a local web app.

Bound to 127.0.0.1 only — nothing is exposed to the network. The UI is served
from templates/ and static/, and a small JSON API drives it.
"""
from __future__ import annotations

import io
from datetime import datetime
from decimal import Decimal, InvalidOperation

from flask import (
    Flask,
    jsonify,
    render_template,
    request,
    send_file,
)

from . import __app_name__, __version__
from .core.db import Database
from .core.engine import CommissionEngine
from .core.exporter import build_xlsx_bytes
from .core.importer import ImportError_, parse_csv_bytes

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def _dec(value, default="0") -> Decimal:
    try:
        return Decimal(str(value).replace(",", "").replace("$", "").strip() or default)
    except (InvalidOperation, AttributeError):
        return Decimal(default)


def create_app(db: Database | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB upload cap
    database = db or Database()

    # The most recent calculation, kept in memory so the user can download the
    # Excel file after reviewing the on-screen results.
    app.last_report = {"report": None}

    @app.context_processor
    def inject_globals():
        return {
            "app_name": __app_name__,
            "version": __version__,
            "company_name": database.get_setting("company_name", "Crescent HR"),
            "year": datetime.now().year,
        }

    # ---- pages -----------------------------------------------------------
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/products")
    def products_page():
        return render_template("settings.html")

    @app.route("/reps")
    def reps_page():
        return render_template("reps.html")

    # ---- settings API ----------------------------------------------------
    @app.get("/api/settings")
    def get_settings():
        s = database.all_settings()
        return jsonify({
            "fiscal_start_month": int(s.get("fiscal_start_month", "1")),
            "tier_basis": s.get("tier_basis", "exclusive"),
            "company_name": s.get("company_name", "Crescent HR"),
            "months": MONTHS,
        })

    @app.post("/api/settings")
    def save_settings():
        data = request.get_json(force=True)
        if "fiscal_start_month" in data:
            database.set_setting("fiscal_start_month", str(int(data["fiscal_start_month"])))
        if "tier_basis" in data and data["tier_basis"] in ("exclusive", "inclusive"):
            database.set_setting("tier_basis", data["tier_basis"])
        if "company_name" in data:
            database.set_setting("company_name", str(data["company_name"]).strip() or "Crescent HR")
        return jsonify({"ok": True})

    # ---- products + tiers + rates ---------------------------------------
    @app.get("/api/config")
    def get_config():
        products = database.list_products()
        tiers = database.list_tiers()
        matrix = database.rate_matrix()
        return jsonify({
            "products": [
                {"id": p.id, "sku": p.sku, "name": p.name, "active": p.active}
                for p in products
            ],
            "tiers": [
                {"id": t.id, "name": t.name, "min_annual_sales": float(t.min_annual_sales)}
                for t in tiers
            ],
            "rates": {
                str(pid): {str(tid): float(pct) for tid, pct in tmap.items()}
                for pid, tmap in matrix.items()
            },
        })

    @app.post("/api/products")
    def save_product():
        d = request.get_json(force=True)
        sku = (d.get("sku") or "").strip()
        name = (d.get("name") or "").strip()
        if not sku or not name:
            return jsonify({"ok": False, "error": "SKU and name are required."}), 400
        try:
            pid = database.upsert_product(sku, name, bool(d.get("active", True)),
                                          d.get("id"))
        except Exception as exc:  # e.g. duplicate SKU
            return jsonify({"ok": False, "error": f"Could not save product: {exc}"}), 400
        return jsonify({"ok": True, "id": pid})

    @app.delete("/api/products/<int:pid>")
    def delete_product(pid):
        database.delete_product(pid)
        return jsonify({"ok": True})

    @app.post("/api/tiers")
    def save_tiers():
        d = request.get_json(force=True)
        tiers = []
        for t in d.get("tiers", []):
            name = (t.get("name") or "").strip()
            if not name:
                continue
            tiers.append((name, _dec(t.get("min_annual_sales", 0))))
        if not tiers:
            return jsonify({"ok": False, "error": "Define at least one tier."}), 400
        database.replace_tiers(tiers)
        return jsonify({"ok": True})

    @app.post("/api/rates")
    def save_rate():
        d = request.get_json(force=True)
        try:
            database.set_rate(int(d["product_id"]), int(d["tier_id"]),
                              _dec(d.get("percent", 0)))
        except (KeyError, ValueError):
            return jsonify({"ok": False, "error": "Invalid rate payload."}), 400
        return jsonify({"ok": True})

    # ---- reps / running totals ------------------------------------------
    @app.get("/api/reps")
    def get_reps():
        s = database.all_settings()
        fy_month = int(s.get("fiscal_start_month", "1"))
        # Use the current fiscal year by default.
        today = datetime.now().date()
        start_year = today.year if today.month >= fy_month else today.year - 1
        fy = request.args.get("fy", f"FY{start_year}")
        tiers = database.list_tiers()
        rows = []
        for rep, total in database.annual_totals_for_year(fy):
            cur = database.tier_for_amount(total)
            nxt = next((t for t in tiers if t.min_annual_sales > total), None)
            rows.append({
                "rep": rep.name,
                "total": float(total),
                "tier": cur.name if cur else "(none)",
                "next_tier": nxt.name if nxt else None,
                "next_at": float(nxt.min_annual_sales) if nxt else None,
            })
        return jsonify({"fiscal_year": fy, "reps": rows})

    @app.post("/api/reps/reset")
    def reset_reps():
        d = request.get_json(force=True) or {}
        database.reset_running_totals(d.get("fiscal_year") or None)
        return jsonify({"ok": True})

    # ---- the main calculation -------------------------------------------
    @app.post("/api/calculate")
    def calculate():
        if "file" not in request.files:
            return jsonify({"ok": False, "error": "No file uploaded."}), 400
        f = request.files["file"]
        commit = request.form.get("commit", "false").lower() == "true"
        try:
            lines, warnings = parse_csv_bytes(f.read())
        except ImportError_ as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

        engine = CommissionEngine(database)
        report = engine.calculate(lines, commit=commit)
        report.warnings = warnings + report.warnings
        app.last_report["report"] = report

        return jsonify({
            "ok": True,
            "committed": report.committed,
            "fiscal_year": report.fiscal_year_label,
            "warnings": report.warnings,
            "rows": [
                {
                    "date": r.line.invoice_date.isoformat(),
                    "invoice": r.line.invoice_number,
                    "rep": r.line.rep_name,
                    "product": r.product.name if r.product else f"{r.line.product_key} (unknown)",
                    "amount": float(r.line.amount),
                    "tier": r.tier_name,
                    "rate": float(r.rate_percent),
                    "commission": float(r.commission),
                    "note": r.note,
                }
                for r in report.results
            ],
        })

    @app.get("/api/report.xlsx")
    def download_report():
        report = app.last_report.get("report")
        if report is None:
            return jsonify({"ok": False, "error": "Run a calculation first."}), 400
        data = build_xlsx_bytes(report, database)
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        fname = f"Commission-Report-{report.fiscal_year_label or 'batch'}-{stamp}.xlsx"
        return send_file(
            io.BytesIO(data),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=fname,
        )

    return app
