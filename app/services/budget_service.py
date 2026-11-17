"""
SpendWise — Budget Management Service (Milestone 1.7)

Provides business logic, database queries, and SQL aggregations for:
  - Calendar month parsing and boundaries for budget planning.
  - CRUD operations for monthly expense category budgets.
  - Strict tenant isolation and positive monetary Decimal enforcement.
  - Dynamic SQL aggregation of actual spending against budgets using live
    Transaction records as the single source of truth.
  - Multi-tier budget status evaluation (NORMAL, WARNING, EXHAUSTED, OVERSPENT).
  - Monthly overall budget utilization and summary metrics.
  - Roll-over / copy of budget allocations from previous calendar months.
"""
from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
import re
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.extensions import db
from app.models.budget import Budget
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.transaction_service import get_accessible_category, parse_and_validate_amount

logger = logging.getLogger(__name__)

# Validates standard YYYY-MM formatted string
_MONTH_REGEX = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

ZERO_MONEY = Decimal("0.00")
ZERO_PERCENT = Decimal("0.0")

# Budget Status Identifiers
STATUS_NORMAL = "NORMAL"
STATUS_WARNING = "WARNING"
STATUS_EXHAUSTED = "EXHAUSTED"
STATUS_OVERSPENT = "OVERSPENT"


def parse_budget_month(
    month_str: str | None = None,
    reference_date: date | None = None,
) -> dict:
    """
    Parse a 'YYYY-MM' string into budget period calendar boundaries and navigation links.

    Unlike the financial dashboard (which restricts navigation to months <= current UTC
    month to prevent historical distortion), budget planning explicitly allows navigating
    into future calendar months (e.g. setting next month's spending limits in advance).

    Falls back safely to the current UTC month if input is None, empty, malformed, or
    outside reasonable calendar boundaries (2000 to 2100).

    Args:
        month_str: Formatted month string, e.g. '2026-11'.
        reference_date: Optional reference date for defaults (defaults to UTC today).

    Returns:
        dict: {
            "year": int,
            "month": int,
            "start_date": date,
            "end_date": date,
            "month_str": str,           # e.g. "2026-11"
            "display_name": str,        # e.g. "November 2026"
            "short_name": str,          # e.g. "Nov 2026"
            "prev_month_str": str,      # e.g. "2026-10"
            "next_month_str": str,      # e.g. "2026-12"
            "prev_year": int,
            "prev_month": int,
            "next_year": int,
            "next_month": int,
            "is_current_month": bool,
        }
    """
    ref = reference_date or datetime.now(timezone.utc).date()
    year = ref.year
    month = ref.month

    if month_str and isinstance(month_str, str):
        match = _MONTH_REGEX.match(month_str.strip())
        if match:
            candidate_year = int(match.group(1))
            candidate_month = int(match.group(2))
            # Model check constraint requires year >= 2000
            if 2000 <= candidate_year <= 2100:
                year = candidate_year
                month = candidate_month

    _, last_day = monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)

    today = datetime.now(timezone.utc).date()
    is_current_month = (year == today.year and month == today.month)

    # Previous calendar month calculation (handles January -> December transition)
    if month == 1:
        prev_year = year - 1
        prev_month = 12
    else:
        prev_year = year
        prev_month = month - 1
    prev_month_str = f"{prev_year:04d}-{prev_month:02d}"

    # Next calendar month calculation (handles December -> January transition)
    if month == 12:
        next_year = year + 1
        next_month = 1
    else:
        next_year = year
        next_month = month + 1
    next_month_str = f"{next_year:04d}-{next_month:02d}"

    return {
        "year": year,
        "month": month,
        "start_date": start_date,
        "end_date": end_date,
        "month_str": f"{year:04d}-{month:02d}",
        "display_name": start_date.strftime("%B %Y"),
        "short_name": start_date.strftime("%b %Y"),
        "prev_month_str": prev_month_str,
        "next_month_str": next_month_str,
        "prev_year": prev_year,
        "prev_month": prev_month,
        "next_year": next_year,
        "next_month": next_month,
        "is_current_month": is_current_month,
    }


def determine_budget_status(allocated: Decimal, spent: Decimal) -> str:
    """
    Determine the budget health status based on unrounded Decimal utilization:
      - Below 80%: NORMAL
      - 80% to below 100%: WARNING
      - Exactly 100%: EXHAUSTED
      - Above 100%: OVERSPENT

    Status determination uses exact unrounded ratios to ensure mathematical correctness
    and avoid false threshold crossings due to display rounding.
    """
    if allocated <= ZERO_MONEY:
        return STATUS_NORMAL

    ratio = spent / allocated

    if ratio < Decimal("0.8"):
        return STATUS_NORMAL
    elif ratio < Decimal("1.0"):
        return STATUS_WARNING
    elif ratio == Decimal("1.0"):
        return STATUS_EXHAUSTED
    else:
        return STATUS_OVERSPENT


def get_budget_by_id(budget_id: int, user_id: int) -> Budget | None:
    """
    Retrieve a specific budget row ensuring strict tenant ownership.

    Returns None if the budget does not exist or belongs to another user.
    """
    return Budget.query.filter(
        Budget.id == budget_id,
        Budget.user_id == user_id,
    ).first()


def get_monthly_budget_summary(user_id: int, year: int, month: int) -> dict:
    """
    Compute dynamic budget tracking and actual spending for a specific user and month.

    Uses an optimized SQL outer-join subquery aggregation to compute actual expenses
    in a single database round-trip without N+1 query overhead.

    Transactions are the authoritative source of actual spending:
      - Only transactions belonging to user_id.
      - Only transactions of type 'EXPENSE'.
      - Only transactions matching the budget's category.
      - Only transactions with transaction_date in [month_start, month_end].

    Returns:
        dict: {
            "year": int,
            "month": int,
            "items": list[dict],         # Individual category budget items
            "total_allocated": Decimal,
            "total_spent": Decimal,
            "total_remaining": Decimal,
            "overall_utilization": Decimal, # Rounded to 0.1% for display
            "budget_count": int,
            "normal_count": int,
            "warning_count": int,
            "exhausted_count": int,
            "overspent_count": int,
            "has_budgets": bool,
        }
    """
    _, last_day = monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)

    # 1. Subquery aggregating actual expense transactions for this user & month
    expense_subquery = (
        db.session.query(
            Transaction.category_id.label("category_id"),
            func.coalesce(func.sum(Transaction.amount), ZERO_MONEY).label("actual_spent"),
            func.count(Transaction.id).label("transaction_count"),
        )
        .filter(
            Transaction.user_id == user_id,
            Transaction.type == "EXPENSE",
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date <= end_date,
        )
        .group_by(Transaction.category_id)
        .subquery()
    )

    # 2. Outer query joining Budget, Category, and the aggregated expenses subquery
    rows = (
        db.session.query(
            Budget,
            Category,
            func.coalesce(expense_subquery.c.actual_spent, ZERO_MONEY).label("actual_spent"),
            func.coalesce(expense_subquery.c.transaction_count, 0).label("transaction_count"),
        )
        .join(Category, Budget.category_id == Category.id)
        .outerjoin(expense_subquery, Budget.category_id == expense_subquery.c.category_id)
        .filter(
            Budget.user_id == user_id,
            Budget.year == year,
            Budget.month == month,
        )
        .order_by(Category.name.asc())
        .all()
    )

    items = []
    total_allocated = ZERO_MONEY
    total_spent = ZERO_MONEY
    normal_count = 0
    warning_count = 0
    exhausted_count = 0
    overspent_count = 0

    for budget, category, raw_spent, tx_count in rows:
        allocated = Decimal(str(budget.amount))
        spent = Decimal(str(raw_spent))
        remaining = allocated - spent

        if allocated > ZERO_MONEY:
            utilization_rate = ((spent / allocated) * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        else:
            utilization_rate = ZERO_PERCENT

        status = determine_budget_status(allocated, spent)

        if status == STATUS_NORMAL:
            normal_count += 1
        elif status == STATUS_WARNING:
            warning_count += 1
        elif status == STATUS_EXHAUSTED:
            exhausted_count += 1
        elif status == STATUS_OVERSPENT:
            overspent_count += 1

        total_allocated += allocated
        total_spent += spent

        items.append({
            "budget": budget,
            "category": category,
            "allocated": allocated,
            "spent": spent,
            "remaining": remaining,
            "utilization_rate": utilization_rate,
            "status": status,
            "transaction_count": int(tx_count),
        })

    total_remaining = total_allocated - total_spent
    if total_allocated > ZERO_MONEY:
        overall_utilization = ((total_spent / total_allocated) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
    else:
        overall_utilization = ZERO_PERCENT

    return {
        "year": year,
        "month": month,
        "items": items,
        "total_allocated": total_allocated,
        "total_spent": total_spent,
        "total_remaining": total_remaining,
        "overall_utilization": overall_utilization,
        "budget_count": len(items),
        "normal_count": normal_count,
        "warning_count": warning_count,
        "exhausted_count": exhausted_count,
        "overspent_count": overspent_count,
        "has_budgets": len(items) > 0,
    }


def create_budget(
    user_id: int,
    category_id: int | str,
    amount_raw: str | Decimal | int,
    year: int | str,
    month: int | str,
) -> tuple[Budget | None, str | None]:
    """
    Create a new monthly spending limit for a user and category.

    Enforces:
      - Category exists, is accessible to user, and is strictly of type 'EXPENSE'.
      - Positive monetary amount with at most two decimal places (rejects floats).
      - Month between 1 and 12, year >= 2000.
      - Duplicate prevention: only one budget per (user_id, category_id, month, year).
      - Automatic transaction rollback on integrity or database errors.

    Returns:
        tuple[Budget | None, str | None]: (budget, None) on success,
                                          (None, error_message) on failure.
    """
    # 1. Parse and validate category
    try:
        cat_id = int(category_id)
    except (ValueError, TypeError):
        return None, "Invalid category selected."

    category = get_accessible_category(cat_id, user_id)
    if not category:
        return None, "Category not found or not accessible."

    if category.type != "EXPENSE":
        return None, f"Budgets can only be set for EXPENSE categories, but '{category.name}' is an INCOME category."

    # 2. Parse and validate year and month
    try:
        y = int(year)
        m = int(month)
    except (ValueError, TypeError):
        return None, "Invalid month or year specified."

    if not (1 <= m <= 12):
        return None, "Month must be between 1 and 12."

    if y < 2000 or y > 2100:
        return None, "Year must be between 2000 and 2100."

    # 3. Parse and validate amount using financial Decimal rules
    try:
        amount = parse_and_validate_amount(amount_raw)
    except ValueError as err:
        return None, str(err)

    # 4. Service-level check for duplicate budget
    existing = Budget.query.filter_by(
        user_id=user_id,
        category_id=cat_id,
        month=m,
        year=y,
    ).first()
    if existing:
        return None, f"A budget for '{category.name}' already exists for {date(y, m, 1).strftime('%B %Y')}."

    # 5. Persist to database
    budget = Budget(
        user_id=user_id,
        category_id=cat_id,
        amount=amount,
        month=m,
        year=y,
    )

    try:
        db.session.add(budget)
        db.session.commit()
        return budget, None
    except IntegrityError as err:
        db.session.rollback()
        logger.warning("IntegrityError creating budget: %s", err)
        return None, f"A budget for '{category.name}' already exists for {date(y, m, 1).strftime('%B %Y')}."
    except SQLAlchemyError as err:
        db.session.rollback()
        logger.error("Database error creating budget: %s", err)
        return None, "Failed to create budget due to a database error."


def update_budget(
    budget_id: int,
    user_id: int,
    amount_raw: str | Decimal | int,
    category_id: int | str | None = None,
) -> tuple[Budget | None, str | None]:
    """
    Update an existing budget allocation and optionally its category.

    Enforces:
      - Budget exists and belongs to user_id.
      - Positive monetary amount with at most two decimal places.
      - If category changes, verifies EXPENSE type and checks duplicate conflict.
      - Automatic rollback on error.

    Returns:
        tuple[Budget | None, str | None]: (budget, None) on success,
                                          (None, error_message) on failure.
    """
    budget = get_budget_by_id(budget_id, user_id)
    if not budget:
        return None, "Budget not found."

    try:
        amount = parse_and_validate_amount(amount_raw)
    except ValueError as err:
        return None, str(err)

    # Optional category update
    if category_id is not None:
        try:
            cat_id = int(category_id)
        except (ValueError, TypeError):
            return None, "Invalid category selected."

        if cat_id != budget.category_id:
            category = get_accessible_category(cat_id, user_id)
            if not category:
                return None, "Category not found or not accessible."

            if category.type != "EXPENSE":
                return None, f"Budgets can only be set for EXPENSE categories, but '{category.name}' is an INCOME category."

            # Check for conflict with another budget in the same month
            duplicate = Budget.query.filter(
                Budget.user_id == user_id,
                Budget.category_id == cat_id,
                Budget.month == budget.month,
                Budget.year == budget.year,
                Budget.id != budget.id,
            ).first()
            if duplicate:
                return None, f"A budget for '{category.name}' already exists for {date(budget.year, budget.month, 1).strftime('%B %Y')}."

            budget.category_id = cat_id

    budget.amount = amount

    try:
        db.session.commit()
        return budget, None
    except IntegrityError as err:
        db.session.rollback()
        logger.warning("IntegrityError updating budget %s: %s", budget_id, err)
        return None, "A budget for this category and month already exists."
    except SQLAlchemyError as err:
        db.session.rollback()
        logger.error("Database error updating budget %s: %s", budget_id, err)
        return None, "Failed to update budget due to a database error."


def delete_budget(budget_id: int, user_id: int) -> tuple[bool, str | None]:
    """
    Delete a budget row owned by user_id.

    Deleting a budget does not delete or alter any underlying transactions or categories.

    Returns:
        tuple[bool, str | None]: (True, None) on success, (False, error_message) on failure.
    """
    budget = get_budget_by_id(budget_id, user_id)
    if not budget:
        return False, "Budget not found."

    try:
        db.session.delete(budget)
        db.session.commit()
        return True, None
    except SQLAlchemyError as err:
        db.session.rollback()
        logger.error("Database error deleting budget %s: %s", budget_id, err)
        return False, "Failed to delete budget due to a database error."


def get_available_expense_categories_for_budget(
    user_id: int,
    year: int,
    month: int,
    current_budget_id: int | None = None,
) -> list[Category]:
    """
    Return all accessible EXPENSE categories that do not already have a budget in the
    specified month/year.

    If current_budget_id is provided (when editing an existing budget), the currently
    assigned category is included in the available list so it remains selected.

    Returns:
        list[Category]: Ordered alphabetically by name.
    """
    # Subquery of category IDs already budgeted in this period for this user
    budgeted_query = db.session.query(Budget.category_id).filter(
        Budget.user_id == user_id,
        Budget.year == year,
        Budget.month == month,
    )

    if current_budget_id is not None:
        budgeted_query = budgeted_query.filter(Budget.id != current_budget_id)

    budgeted_category_ids = {row[0] for row in budgeted_query.all()}

    # Fetch all accessible EXPENSE categories
    accessible = (
        Category.query.filter(
            or_(Category.user_id == user_id, Category.user_id.is_(None)),
            Category.type == "EXPENSE",
        )
        .order_by(Category.name.asc())
        .all()
    )

    return [cat for cat in accessible if cat.id not in budgeted_category_ids]


def copy_previous_month_budgets(
    user_id: int,
    target_year: int,
    target_month: int,
) -> tuple[int, str | None]:
    """
    Copy all budget allocations from the prior calendar month into target_month.

    Enforces:
      - Correct calendar transitions, including January -> previous December.
      - Preserves existing allocations: any category already budgeted in target_month
        is skipped and never overwritten.
      - Fully atomic: writes all copied budgets in a single database transaction.
      - Rolls back cleanly on error.

    Returns:
        tuple[int, str | None]: (copied_count, None) on success,
                                (0, message) if no budgets to copy or on error.
    """
    if not (1 <= target_month <= 12):
        return 0, "Invalid target month."

    if target_year < 2000 or target_year > 2100:
        return 0, "Invalid target year."

    # Compute source month (previous calendar month)
    if target_month == 1:
        source_year = target_year - 1
        source_month = 12
    else:
        source_year = target_year
        source_month = target_month - 1

    if source_year < 2000:
        return 0, "Cannot copy budgets from before year 2000."

    # Retrieve source month budgets for user
    prev_budgets = (
        Budget.query.filter_by(
            user_id=user_id,
            year=source_year,
            month=source_month,
        )
        .all()
    )

    source_period_name = date(source_year, source_month, 1).strftime("%B %Y")
    target_period_name = date(target_year, target_month, 1).strftime("%B %Y")

    if not prev_budgets:
        return 0, f"No budgets found in {source_period_name} to copy."

    # Fetch categories already budgeted in target month
    existing_cat_ids = {
        row[0]
        for row in db.session.query(Budget.category_id)
        .filter_by(
            user_id=user_id,
            year=target_year,
            month=target_month,
        )
        .all()
    }

    # Filter budgets to copy
    to_copy = [pb for pb in prev_budgets if pb.category_id not in existing_cat_ids]

    if not to_copy:
        return 0, f"All categories from {source_period_name} already have budgets in {target_period_name}."

    new_budgets = [
        Budget(
            user_id=user_id,
            category_id=pb.category_id,
            amount=pb.amount,
            month=target_month,
            year=target_year,
        )
        for pb in to_copy
    ]

    try:
        db.session.add_all(new_budgets)
        db.session.commit()
        return len(new_budgets), None
    except IntegrityError as err:
        db.session.rollback()
        logger.warning("IntegrityError copying previous month budgets: %s", err)
        return 0, "Could not copy budgets due to a duplicate constraint conflict."
    except SQLAlchemyError as err:
        db.session.rollback()
        logger.error("Database error copying previous month budgets: %s", err)
        return 0, "Failed to copy budgets due to a database error."
