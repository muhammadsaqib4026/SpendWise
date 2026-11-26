"""
Dashboard Service for SpendWise.

Provides analytical queries and SQL aggregations for dashboard metrics:
  - All-time cumulative balance.
  - Selected-period (monthly) income, expense, and net savings.
  - Category-wise expense breakdown with percentages.
  - Multi-month historical trend aggregation.
  - Recent transaction ledger previews.

Guarantees:
  - Strict tenant isolation: every query is scoped to the provided user_id.
  - Monetary precision: all sums, differences, and rates use Python Decimal; zero float conversions.
  - Cross-database compatibility: avoids dialect-specific SQL date functions.
  - Database-level aggregation: never loads full transaction history into Python memory.
"""
from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
import re
from sqlalchemy import func

from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_service import get_monthly_budget_summary

logger = logging.getLogger(__name__)

# Validates standard YYYY-MM formatted string
_MONTH_REGEX = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

ZERO_MONEY = Decimal("0.00")
ZERO_PERCENT = Decimal("0.0")


def parse_selected_month(
    month_str: str | None = None,
    reference_date: date | None = None,
) -> dict:
    """
    Parse a 'YYYY-MM' string into month boundaries and display attributes.

    Falls back safely to the current UTC month if input is None, empty,
    malformed, or out of range.

    Args:
        month_str: Formatted month string, e.g. '2026-11'.
        reference_date: Optional reference date for defaults (defaults to UTC today).

    Returns:
        dict: {
            "start_date": date,
            "end_date": date,
            "month_str": str (e.g. "2026-11"),
            "display_name": str (e.g. "November 2026"),
            "year": int,
            "month": int,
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
            # Validate reasonable calendar bounds
            if 1900 <= candidate_year <= 2100:
                year = candidate_year
                month = candidate_month

    _, last_day = monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)

    today = datetime.now(timezone.utc).date()
    is_current_month = (year == today.year and month == today.month)

    # Previous calendar month
    if month == 1:
        prev_year = year - 1
        prev_month = 12
    else:
        prev_year = year
        prev_month = month - 1
    prev_month_str = f"{prev_year:04d}-{prev_month:02d}"

    # Next calendar month
    if month == 12:
        next_year = year + 1
        next_month = 1
    else:
        next_year = year
        next_month = month + 1
    next_month_str = f"{next_year:04d}-{next_month:02d}"

    # Disallow navigation into future months
    can_navigate_next = (year, month) < (ref.year, ref.month)

    return {
        "start_date": start_date,
        "end_date": end_date,
        "month_str": f"{year:04d}-{month:02d}",
        "display_name": start_date.strftime("%B %Y"),
        "year": year,
        "month": month,
        "is_current_month": is_current_month,
        "prev_month_str": prev_month_str,
        "next_month_str": next_month_str,
        "can_navigate_next": can_navigate_next,
    }


def get_all_time_balance(user_id: int) -> dict:
    """
    Calculate all-time cumulative income, expense, and net balance for a user.

    Uses a single aggregate query grouped by transaction type.

    Returns:
        dict: {
            "total_income": Decimal,
            "total_expense": Decimal,
            "net_balance": Decimal,
            "transaction_count": int,
        }
    """
    rows = (
        db.session.query(
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0).label("total_amount"),
            func.count(Transaction.id).label("count"),
        )
        .filter(Transaction.user_id == user_id)
        .group_by(Transaction.type)
        .all()
    )

    total_income = ZERO_MONEY
    total_expense = ZERO_MONEY
    tx_count = 0

    for r in rows:
        amount = Decimal(str(r.total_amount))
        tx_count += r.count
        if r.type == "INCOME":
            total_income = amount
        elif r.type == "EXPENSE":
            total_expense = amount

    net_balance = total_income - total_expense

    return {
        "total_income": total_income,
        "total_expense": total_expense,
        "net_balance": net_balance,
        "transaction_count": tx_count,
    }


def get_period_summary(user_id: int, start_date: date, end_date: date) -> dict:
    """
    Aggregate income, expense, net savings, and savings rate for a specific date range.

    Financial Rules:
      - Period net savings = period income - period expense.
      - Savings rate = (net savings / period income) * 100.
      - If period income is 0, savings rate is 0.0%.
      - Negative savings rates are supported (expenses exceed income).

    Returns:
        dict: {
            "income": Decimal,
            "expense": Decimal,
            "net_savings": Decimal,
            "savings_rate": Decimal,
            "transaction_count": int,
        }
    """
    rows = (
        db.session.query(
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0).label("total_amount"),
            func.count(Transaction.id).label("count"),
        )
        .filter(Transaction.user_id == user_id)
        .filter(Transaction.transaction_date >= start_date)
        .filter(Transaction.transaction_date <= end_date)
        .group_by(Transaction.type)
        .all()
    )

    income = ZERO_MONEY
    expense = ZERO_MONEY
    tx_count = 0

    for r in rows:
        amount = Decimal(str(r.total_amount))
        tx_count += r.count
        if r.type == "INCOME":
            income = amount
        elif r.type == "EXPENSE":
            expense = amount

    net_savings = income - expense

    if income > ZERO_MONEY:
        savings_rate = ((net_savings / income) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
    else:
        savings_rate = ZERO_PERCENT

    return {
        "income": income,
        "expense": expense,
        "net_savings": net_savings,
        "savings_rate": savings_rate,
        "transaction_count": tx_count,
    }


def get_category_expense_breakdown(
    user_id: int,
    start_date: date,
    end_date: date,
) -> list[dict]:
    """
    Compute total expenses grouped by category for a specific date range.

    Prevents division by zero: if total period expense is 0, percentage is 0.0%.
    Results are sorted from highest expense to lowest.

    Returns:
        list[dict]: Each item contains:
            - category_id: int
            - category_name: str
            - total_amount: Decimal
            - percentage: Decimal (e.g. Decimal("35.5"))
            - transaction_count: int
    """
    rows = (
        db.session.query(
            Category.id.label("category_id"),
            Category.name.label("category_name"),
            func.coalesce(func.sum(Transaction.amount), 0).label("total_amount"),
            func.count(Transaction.id).label("transaction_count"),
        )
        .join(Transaction, Transaction.category_id == Category.id)
        .filter(Transaction.user_id == user_id)
        .filter(Transaction.type == "EXPENSE")
        .filter(Transaction.transaction_date >= start_date)
        .filter(Transaction.transaction_date <= end_date)
        .group_by(Category.id, Category.name)
        .order_by(func.sum(Transaction.amount).desc(), Category.name.asc())
        .all()
    )

    total_expense = sum((Decimal(str(r.total_amount)) for r in rows), ZERO_MONEY)

    breakdown = []
    for r in rows:
        cat_amount = Decimal(str(r.total_amount))
        if total_expense > ZERO_MONEY:
            percentage = ((cat_amount / total_expense) * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        else:
            percentage = ZERO_PERCENT

        breakdown.append({
            "category_id": r.category_id,
            "category_name": r.category_name,
            "total_amount": cat_amount,
            "percentage": percentage,
            "transaction_count": r.transaction_count,
        })

    return breakdown


def get_monthly_trend(
    user_id: int,
    months: int = 6,
    reference_date: date | None = None,
) -> list[dict]:
    """
    Generate an array of consecutive monthly summaries ending at the reference month.

    Always returns exactly `months` (default 6) consecutive buckets in chronological
    order, with zero values (Decimal("0.00")) for months with no activity.

    Avoids dialect-specific SQL date truncation by calculating exact calendar
    boundaries in Python and querying with standard SQL comparison operators.

    Returns:
        list[dict]: List of consecutive monthly summaries:
            - month_str: str (e.g. "2026-06")
            - label: str (e.g. "Jun 2026")
            - short_label: str (e.g. "Jun")
            - year: int
            - month: int
            - income: Decimal
            - expense: Decimal
            - net_savings: Decimal
    """
    if months < 1:
        months = 6

    ref = reference_date or datetime.now(timezone.utc).date()
    curr_year = ref.year
    curr_month = ref.month

    # Generate chronologically ordered (year, month) pairs ending at reference month
    month_pairs: list[tuple[int, int]] = []
    for i in range(months - 1, -1, -1):
        m = curr_month - i
        y = curr_year
        while m <= 0:
            m += 12
            y -= 1
        month_pairs.append((y, m))

    trend: list[dict] = []
    for y, m in month_pairs:
        _, last_day = monthrange(y, m)
        m_start = date(y, m, 1)
        m_end = date(y, m, last_day)

        summary = get_period_summary(user_id, m_start, m_end)

        trend.append({
            "month_str": f"{y:04d}-{m:02d}",
            "label": m_start.strftime("%b %Y"),
            "short_label": m_start.strftime("%b"),
            "year": y,
            "month": m,
            "income": summary["income"],
            "expense": summary["expense"],
            "net_savings": summary["net_savings"],
        })

    return trend


def get_recent_transactions(user_id: int, limit: int = 5) -> list[Transaction]:
    """
    Retrieve the most recent transactions for a user, ordered by date and ID descending.

    Optimized by the composite index (user_id, transaction_date).
    """
    if limit < 1:
        limit = 5

    return (
        Transaction.query.filter(Transaction.user_id == user_id)
        .order_by(Transaction.transaction_date.desc(), Transaction.id.desc())
        .limit(limit)
        .all()
    )


def get_dashboard_data(
    user_id: int,
    selected_month: str | None = None,
    reference_date: date | None = None,
) -> dict:
    """
    Consolidate all dashboard analytical queries and reporting metrics for a user.

    Returns:
        dict: Structured bundle containing:
            - period: Month boundaries and display attributes.
            - all_time: Cumulative totals and balance.
            - period_summary: Current selected month metrics (income, expense, savings, rate).
            - category_breakdown: Expenses categorized with percentages.
            - monthly_trend: Rolling multi-month historical summaries.
            - recent_transactions: Up to 5 most recent transactions.
            - has_any_transactions: True if user has any transactions all-time.
            - has_period_transactions: True if activity exists in the selected month.
    """
    period_info = parse_selected_month(selected_month, reference_date=reference_date)
    all_time = get_all_time_balance(user_id)
    period_summary = get_period_summary(
        user_id,
        period_info["start_date"],
        period_info["end_date"],
    )
    category_breakdown = get_category_expense_breakdown(
        user_id,
        period_info["start_date"],
        period_info["end_date"],
    )
    monthly_trend = get_monthly_trend(
        user_id,
        months=6,
        reference_date=period_info["end_date"],
    )
    recent_transactions = get_recent_transactions(user_id, limit=5)

    # 7. Monthly budget summary for the selected period
    try:
        budget_summary = get_monthly_budget_summary(
            user_id=user_id,
            year=period_info["year"],
            month=period_info["month"],
        )
        budget_summary["available"] = True
    except Exception as exc:
        logger.error(
            "Failed to retrieve budget summary for user_id=%s, period=%04d-%02d: %s",
            user_id,
            period_info["year"],
            period_info["month"],
            exc,
            exc_info=True,
        )
        budget_summary = {
            "available": False,
            "year": period_info["year"],
            "month": period_info["month"],
            "items": [],
            "total_allocated": None,
            "total_spent": None,
            "total_remaining": None,
            "overall_utilization": None,
            "budget_count": 0,
            "normal_count": 0,
            "warning_count": 0,
            "exhausted_count": 0,
            "overspent_count": 0,
            "has_budgets": False,
            "attention_items": [],
            "total_attention_count": 0,
        }

    # Extract categories requiring attention (WARNING, EXHAUSTED, OVERSPENT)
    if budget_summary["available"]:
        attention_items = [
            item for item in budget_summary.get("items", [])
            if item.get("status") in ("WARNING", "EXHAUSTED", "OVERSPENT")
        ]
        # Sort attention categories: highest utilization rate first
        attention_items.sort(
            key=lambda x: x.get("utilization_rate", ZERO_PERCENT),
            reverse=True,
        )
        budget_summary["attention_items"] = attention_items[:3]
        budget_summary["total_attention_count"] = len(attention_items)

    has_any_transactions = all_time["transaction_count"] > 0
    has_period_transactions = period_summary["transaction_count"] > 0

    return {
        "period": period_info,
        "all_time": all_time,
        "period_summary": period_summary,
        "category_breakdown": category_breakdown,
        "monthly_trend": monthly_trend,
        "recent_transactions": recent_transactions,
        "budget_summary": budget_summary,
        "has_any_transactions": has_any_transactions,
        "has_period_transactions": has_period_transactions,
    }
