from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.extensions import db
from app.services.dashboard_service import get_dashboard_data

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """
    Application home page.

    Authenticated users are redirected directly to their dashboard.
    Unauthenticated visitors are presented with the public landing page.
    """
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return render_template("dashboard/index.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    """
    Personal financial dashboard for authenticated users.

    Displays all-time net balance, selected-period metrics (income, expenses,
    net savings, savings rate), monthly navigation, expense breakdown by
    category, and recent transaction history.
    """
    selected_month = request.args.get("month", "").strip() or None
    data = get_dashboard_data(user_id=current_user.id, selected_month=selected_month)

    # Prepare chart payload for Chart.js client-side rendering.
    # Note: Backend financial calculations remain strictly in Python Decimal.
    # Conversion to float is performed only here in the payload dictionary
    # for JSON serialization consumed by Chart.js.
    chart_payload = {
        "trend": {
            "labels": [b["short_label"] for b in data["monthly_trend"]],
            "full_labels": [b["label"] for b in data["monthly_trend"]],
            "income": [float(b["income"]) for b in data["monthly_trend"]],
            "expense": [float(b["expense"]) for b in data["monthly_trend"]],
        },
        "categories": {
            "labels": [c["category_name"] for c in data["category_breakdown"]],
            "amounts": [float(c["total_amount"]) for c in data["category_breakdown"]],
            "percentages": [float(c["percentage"]) for c in data["category_breakdown"]],
        },
        "has_expenses": len(data["category_breakdown"]) > 0,
        "has_any_transactions": data["has_any_transactions"],
    }

    return render_template(
        "dashboard/index.html",
        chart_payload=chart_payload,
        **data,
    )


@main_bp.route("/health")
def health_check():
    """
    Application health-check endpoint.

    Returns a simple JSON response confirming the Flask application process
    is running. Does not verify database connectivity — use /health/db for
    that purpose.
    """
    return jsonify({"status": "ok"}), 200


@main_bp.route("/health/db")
def health_db():
    """
    Database connectivity health-check endpoint.

    Executes a minimal `SELECT 1` query through SQLAlchemy to verify that
    the application can reach and query the configured database.

    Returns:
        200 {"status": "ok", "database": "reachable"}  — connection succeeded.
        503 {"status": "error", "database": "unreachable", "detail": "..."}
            — connection failed; detail contains the error message to aid
              diagnosis without exposing internal stack traces.
    """
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "database": "reachable"}), 200
    except OperationalError as exc:
        return jsonify({
            "status": "error",
            "database": "unreachable",
            "detail": str(exc.orig),
        }), 503
    except SQLAlchemyError as exc:
        return jsonify({
            "status": "error",
            "database": "unreachable",
            "detail": str(exc),
        }), 503
