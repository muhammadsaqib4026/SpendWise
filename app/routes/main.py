from flask import Blueprint, jsonify, render_template
from flask_login import current_user, login_required
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.extensions import db

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Application home page."""
    return render_template("dashboard/index.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    """
    Minimal protected route for authenticated users.

    Demonstrates and verifies route protection via Flask-Login's @login_required.
    Unauthenticated users are redirected to /auth/login?next=/dashboard.
    """
    return render_template("dashboard/index.html")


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

    HTTP 503 (Service Unavailable) is the semantically correct status when
    a downstream dependency (the database) cannot be reached.
    """
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "database": "reachable"}), 200
    except OperationalError as exc:
        # OperationalError covers connection refused, wrong credentials,
        # host unreachable, and similar infrastructure-level failures.
        return jsonify({
            "status": "error",
            "database": "unreachable",
            "detail": str(exc.orig),
        }), 503
    except SQLAlchemyError as exc:
        # Catch-all for any other SQLAlchemy-level failure.
        return jsonify({
            "status": "error",
            "database": "unreachable",
            "detail": str(exc),
        }), 503
