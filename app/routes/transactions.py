from datetime import date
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

from app.models.transaction import Transaction
from app.services.transaction_service import (
    create_transaction,
    delete_transaction,
    get_accessible_categories,
    get_user_transactions,
    update_transaction,
)

transactions_bp = Blueprint("transactions", __name__, url_prefix="/transactions")


@transactions_bp.route("", methods=["GET"])
@login_required
def list_transactions():
    """
    Display paginated list of transactions owned by the authenticated user,
    with optional filtering by type, category, and date range.
    """
    type_filter = request.args.get("type", "").strip().upper() or None
    category_id = request.args.get("category_id", "").strip() or None
    start_date = request.args.get("start_date", "").strip() or None
    end_date = request.args.get("end_date", "").strip() or None
    page = request.args.get("page", 1)

    try:
        pagination = get_user_transactions(
            user_id=current_user.id,
            transaction_type=type_filter,
            category_id=category_id,
            start_date=start_date,
            end_date=end_date,
            page=page,
        )
    except ValueError as err:
        flash(str(err), "warning")
        pagination = get_user_transactions(
            user_id=current_user.id,
            transaction_type=type_filter,
            category_id=category_id,
            page=page,
        )

    categories = get_accessible_categories(current_user.id)

    return render_template(
        "transactions/list.html",
        pagination=pagination,
        categories=categories,
        current_type=type_filter,
        current_category_id=category_id,
        start_date=start_date,
        end_date=end_date,
    )


@transactions_bp.route("/new", methods=["GET", "POST"])
@login_required
def new_transaction():
    """
    Create a new transaction for the authenticated user.
    """
    default_date_str = date.today().isoformat()

    if request.method == "POST":
        transaction_type = request.form.get("type")
        amount = request.form.get("amount")
        category_id = request.form.get("category_id")
        transaction_date = request.form.get("transaction_date")
        description = request.form.get("description")

        tx, error = create_transaction(
            user_id=current_user.id,
            transaction_type=transaction_type,
            amount_raw=amount,
            category_id=category_id,
            transaction_date_raw=transaction_date,
            description=description,
        )

        if error:
            flash(error, "danger")
            categories = get_accessible_categories(current_user.id)
            return (
                render_template(
                    "transactions/form.html",
                    categories=categories,
                    transaction=None,
                    form_data=request.form,
                    default_date=default_date_str,
                ),
                400,
            )

        flash("Transaction created successfully.", "success")
        return redirect(url_for("transactions.list_transactions"))

    categories = get_accessible_categories(current_user.id)
    return render_template(
        "transactions/form.html",
        categories=categories,
        transaction=None,
        form_data=None,
        default_date=default_date_str,
    )


@transactions_bp.route("/<int:id>/edit", methods=["GET", "POST"])
@login_required
def edit_transaction(id: int):
    """
    Edit an existing transaction owned by the authenticated user.
    Enforces ownership isolation: returns HTTP 404 for transactions
    belonging to other users or nonexistent IDs.
    """
    tx = Transaction.query.filter_by(id=id, user_id=current_user.id).first()
    if tx is None:
        abort(404)

    default_date_str = date.today().isoformat()

    if request.method == "POST":
        transaction_type = request.form.get("type")
        amount = request.form.get("amount")
        category_id = request.form.get("category_id")
        transaction_date = request.form.get("transaction_date")
        description = request.form.get("description")

        updated_tx, error = update_transaction(
            transaction_id=id,
            user_id=current_user.id,
            transaction_type=transaction_type,
            amount_raw=amount,
            category_id=category_id,
            transaction_date_raw=transaction_date,
            description=description,
        )

        if error:
            flash(error, "danger")
            categories = get_accessible_categories(current_user.id)
            return (
                render_template(
                    "transactions/form.html",
                    categories=categories,
                    transaction=tx,
                    form_data=request.form,
                    default_date=default_date_str,
                ),
                400,
            )

        flash("Transaction updated successfully.", "success")
        return redirect(url_for("transactions.list_transactions"))

    categories = get_accessible_categories(current_user.id)
    return render_template(
        "transactions/form.html",
        categories=categories,
        transaction=tx,
        form_data=None,
        default_date=default_date_str,
    )


@transactions_bp.route("/<int:id>/delete", methods=["POST"])
@login_required
def delete_transaction_route(id: int):
    """
    Delete a transaction owned by the authenticated user.
    POST-only and protected by CSRF. Returns HTTP 404 for foreign or
    nonexistent transactions.
    """
    tx = Transaction.query.filter_by(id=id, user_id=current_user.id).first()
    if tx is None:
        abort(404)

    success, error = delete_transaction(transaction_id=id, user_id=current_user.id)
    if not success:
        flash(error or "Could not delete transaction.", "danger")
        return redirect(url_for("transactions.list_transactions")), 400

    flash("Transaction deleted successfully.", "success")
    return redirect(url_for("transactions.list_transactions"))
