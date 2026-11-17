"""
SpendWise — Budget Management Blueprint (Milestone 1.7, Stage 2)

Provides route handlers and HTTP endpoints for:
  - Viewing monthly budgets and spending progress (/budgets).
  - Creating new monthly category budgets (/budgets/new).
  - Editing existing budget limits (/budgets/<id>/edit).
  - Deleting budgets (/budgets/<id>/delete).
  - Copying budget allocations from the prior month (/budgets/copy-previous).

Security and Architectural Principles:
  - All routes enforce @login_required.
  - Strict multi-tenant isolation: every operation is scoped to current_user.id.
  - Foreign and nonexistent budget IDs return HTTP 404.
  - State-changing operations require HTTP POST with active CSRF protection.
  - Business calculations and validation are delegated exclusively to budget_service.
"""
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.services.budget_service import (
    copy_previous_month_budgets,
    create_budget,
    delete_budget,
    get_available_expense_categories_for_budget,
    get_budget_by_id,
    get_monthly_budget_summary,
    parse_budget_month,
    update_budget,
)

budgets_bp = Blueprint("budgets", __name__, url_prefix="/budgets")


@budgets_bp.route("", methods=["GET"])
@budgets_bp.route("/", methods=["GET"])
@login_required
def list_budgets():
    """
    Display budget ledger, summary metrics, and spending progress for the selected month.

    Query Parameters:
        month (str, optional): Target month in 'YYYY-MM' format (defaults to current month).
    """
    month_param = request.args.get("month", "").strip() or None
    period = parse_budget_month(month_str=month_param)

    summary = get_monthly_budget_summary(
        user_id=current_user.id,
        year=period["year"],
        month=period["month"],
    )

    available_categories = get_available_expense_categories_for_budget(
        user_id=current_user.id,
        year=period["year"],
        month=period["month"],
    )

    return render_template(
        "budgets/list.html",
        period=period,
        summary=summary,
        available_categories=available_categories,
    )


@budgets_bp.route("/new", methods=["GET", "POST"])
@login_required
def new_budget():
    """
    Display and process budget creation for an accessible expense category.

    Query Parameters (GET):
        month (str, optional): Pre-fills target month in 'YYYY-MM' format.
    """
    month_param = request.args.get("month", "").strip() or None
    period = parse_budget_month(month_str=month_param)

    if request.method == "POST":
        category_id = request.form.get("category_id")
        amount = request.form.get("amount")
        year = request.form.get("year")
        month = request.form.get("month")

        # Fallback to period defaults if year or month were not present in form
        if not year or not month:
            year = period["year"]
            month = period["month"]

        budget, error = create_budget(
            user_id=current_user.id,
            category_id=category_id,
            amount_raw=amount,
            year=year,
            month=month,
        )

        if error:
            flash(error, "danger")
            # Parse period for redisplay
            try:
                period = parse_budget_month(f"{int(year):04d}-{int(month):02d}")
            except (ValueError, TypeError):
                pass

            available_categories = get_available_expense_categories_for_budget(
                user_id=current_user.id,
                year=period["year"],
                month=period["month"],
            )

            return (
                render_template(
                    "budgets/form.html",
                    period=period,
                    available_categories=available_categories,
                    budget=None,
                    form_data=request.form,
                ),
                400,
            )

        target_month_str = f"{budget.year:04d}-{budget.month:02d}"
        flash(f"Budget for '{budget.category.name}' created successfully.", "success")
        return redirect(url_for("budgets.list_budgets", month=target_month_str))

    available_categories = get_available_expense_categories_for_budget(
        user_id=current_user.id,
        year=period["year"],
        month=period["month"],
    )

    return render_template(
        "budgets/form.html",
        period=period,
        available_categories=available_categories,
        budget=None,
        form_data=None,
    )


@budgets_bp.route("/<int:budget_id>/edit", methods=["GET", "POST"])
@login_required
def edit_budget(budget_id: int):
    """
    Display and process budget updates for an existing budget owned by the authenticated user.

    Returns HTTP 404 for nonexistent or foreign budget IDs.
    """
    budget = get_budget_by_id(budget_id=budget_id, user_id=current_user.id)
    if budget is None:
        abort(404)

    period = parse_budget_month(f"{budget.year:04d}-{budget.month:02d}")

    if request.method == "POST":
        amount = request.form.get("amount")
        category_id = request.form.get("category_id")

        updated_budget, error = update_budget(
            budget_id=budget.id,
            user_id=current_user.id,
            amount_raw=amount,
            category_id=category_id,
        )

        if error:
            flash(error, "danger")
            available_categories = get_available_expense_categories_for_budget(
                user_id=current_user.id,
                year=budget.year,
                month=budget.month,
                current_budget_id=budget.id,
            )
            return (
                render_template(
                    "budgets/form.html",
                    period=period,
                    available_categories=available_categories,
                    budget=budget,
                    form_data=request.form,
                ),
                400,
            )

        target_month_str = f"{updated_budget.year:04d}-{updated_budget.month:02d}"
        flash(f"Budget for '{updated_budget.category.name}' updated successfully.", "success")
        return redirect(url_for("budgets.list_budgets", month=target_month_str))

    available_categories = get_available_expense_categories_for_budget(
        user_id=current_user.id,
        year=budget.year,
        month=budget.month,
        current_budget_id=budget.id,
    )

    return render_template(
        "budgets/form.html",
        period=period,
        available_categories=available_categories,
        budget=budget,
        form_data=None,
    )


@budgets_bp.route("/<int:budget_id>/delete", methods=["POST"])
@login_required
def delete_budget_route(budget_id: int):
    """
    Delete a budget owned by the authenticated user.

    POST-only and protected by CSRF. Returns HTTP 404 for foreign or nonexistent IDs.
    """
    budget = get_budget_by_id(budget_id=budget_id, user_id=current_user.id)
    if budget is None:
        abort(404)

    target_month_str = f"{budget.year:04d}-{budget.month:02d}"
    category_name = budget.category.name

    success, error = delete_budget(budget_id=budget.id, user_id=current_user.id)
    if not success:
        flash(error or "Could not delete budget.", "danger")
        return redirect(url_for("budgets.list_budgets", month=target_month_str)), 400

    flash(f"Budget for '{category_name}' deleted successfully.", "success")
    return redirect(url_for("budgets.list_budgets", month=target_month_str))


@budgets_bp.route("/copy-previous", methods=["POST"])
@login_required
def copy_previous_month():
    """
    Copy previous month's budget allocations into the specified target month.

    Accepts target month via form fields 'year' and 'month', or 'month_str'.
    POST-only and protected by CSRF.
    """
    year_raw = request.form.get("year")
    month_raw = request.form.get("month")
    month_str = request.form.get("month_str")

    if year_raw and month_raw:
        try:
            target_year = int(year_raw)
            target_month = int(month_raw)
        except (ValueError, TypeError):
            flash("Invalid target month specified.", "danger")
            return redirect(url_for("budgets.list_budgets")), 400
    elif month_str:
        period = parse_budget_month(month_str=month_str)
        target_year = period["year"]
        target_month = period["month"]
    else:
        period = parse_budget_month()
        target_year = period["year"]
        target_month = period["month"]

    target_month_str = f"{target_year:04d}-{target_month:02d}"

    copied_count, error = copy_previous_month_budgets(
        user_id=current_user.id,
        target_year=target_year,
        target_month=target_month,
    )

    if copied_count > 0:
        flash(f"Successfully copied {copied_count} budget(s) from the previous month.", "success")
    else:
        flash(error or "No budgets copied.", "info")

    return redirect(url_for("budgets.list_budgets", month=target_month_str))
