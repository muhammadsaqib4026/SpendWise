from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import logging
from sqlalchemy import or_, sql
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError

from app.extensions import db
from app.models.category import Category, validate_category_access
from app.models.transaction import Transaction, validate_transaction_consistency

logger = logging.getLogger(__name__)

DEFAULT_PER_PAGE = 15
MAX_PER_PAGE = 50
VALID_TRANSACTION_TYPES = {"INCOME", "EXPENSE"}


def parse_and_validate_amount(amount_raw: str | Decimal | int | None) -> Decimal:
    """
    Parse and validate a monetary amount using Decimal.

    Enforces:
      - Reject float values entirely.
      - Reject empty, non-numeric, NaN, and infinite representations.
      - Reject representations with more than two decimal places (inspecting
        the original exponent before any normalization, including trailing zeros).
      - Reject zero and negative values.
    """
    if isinstance(amount_raw, float):
        raise ValueError("Floating-point values are not permitted for financial amounts.")

    if amount_raw is None:
        raise ValueError("Amount is required.")

    if isinstance(amount_raw, str):
        cleaned = amount_raw.strip()
        if not cleaned:
            raise ValueError("Amount is required.")
        try:
            d = Decimal(cleaned)
        except InvalidOperation:
            raise ValueError("Amount must be a valid numeric value.")
    elif isinstance(amount_raw, (Decimal, int)):
        d = Decimal(amount_raw)
    else:
        raise ValueError("Amount must be a valid numeric string, Decimal, or integer.")

    if d.is_nan() or d.is_infinite():
        raise ValueError("Amount must be a finite numeric value.")

    # Inspect the original Decimal exponent before any normalization.
    # Exponents < -2 represent more than 2 decimal places (e.g. -3 for 10.500 or 10.123).
    if isinstance(d.as_tuple().exponent, int) and d.as_tuple().exponent < -2:
        raise ValueError("Amount cannot have more than two decimal places.")

    if d <= Decimal("0"):
        raise ValueError("Amount must be strictly greater than zero.")

    return d


def parse_and_validate_date(date_raw: str | date | datetime | None) -> date:
    """
    Parse and validate a transaction date.

    Accepts:
      - datetime.date (or datetime.datetime converted to date)
      - string in strict ISO format 'YYYY-MM-DD'
    """
    if date_raw is None:
        raise ValueError("Transaction date is required.")

    if isinstance(date_raw, datetime):
        return date_raw.date()

    if isinstance(date_raw, date):
        return date_raw

    if isinstance(date_raw, str):
        cleaned = date_raw.strip()
        if not cleaned:
            raise ValueError("Transaction date is required.")
        try:
            return datetime.strptime(cleaned, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Invalid date format. Expected YYYY-MM-DD.")

    raise ValueError("Invalid date type.")


def validate_date_range(start_date: date | None, end_date: date | None) -> None:
    """
    Validate that start_date is not later than end_date.
    """
    if start_date and end_date and start_date > end_date:
        raise ValueError("Start date cannot be after end date.")


def get_accessible_category(category_id: int, user_id: int) -> Category | None:
    """
    Retrieve a category if it is accessible to the user (system-wide or owned).
    Returns None if the category does not exist or belongs to another user.
    """
    return Category.query.filter(
        Category.id == category_id,
        or_(Category.user_id == user_id, Category.user_id.is_(None)),
    ).first()


def get_accessible_categories(user_id: int, category_type: str | None = None) -> list[Category]:
    """
    Return all categories accessible to the user, optionally filtered by type.
    """
    query = Category.query.filter(
        or_(Category.user_id == user_id, Category.user_id.is_(None))
    )
    if category_type in VALID_TRANSACTION_TYPES:
        query = query.filter(Category.type == category_type)

    return query.order_by(Category.name.asc()).all()


def get_user_transactions(
    user_id: int,
    transaction_type: str | None = None,
    category_id: int | str | None = None,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    page: int | str = 1,
    per_page: int | str = DEFAULT_PER_PAGE,
):
    """
    Retrieve a paginated list of transactions owned by the user, with optional filters.

    Enforces:
      - Safe pagination clamping (page >= 1, 1 <= per_page <= MAX_PER_PAGE).
      - Strict date parsing and date range validation.
      - When an inaccessible category_id is supplied, returns zero results
        rather than silently removing or ignoring the filter.
      - Inclusive date boundaries.
    """
    # Sanitize pagination parameters
    try:
        page_num = int(page)
        if page_num < 1:
            page_num = 1
    except (ValueError, TypeError):
        page_num = 1

    try:
        per_page_num = int(per_page)
        if per_page_num < 1:
            per_page_num = DEFAULT_PER_PAGE
        elif per_page_num > MAX_PER_PAGE:
            per_page_num = MAX_PER_PAGE
    except (ValueError, TypeError):
        per_page_num = DEFAULT_PER_PAGE

    # Base query strictly scoped to current user
    query = Transaction.query.filter(Transaction.user_id == user_id)

    # Filter by transaction type
    if transaction_type in VALID_TRANSACTION_TYPES:
        query = query.filter(Transaction.type == transaction_type)

    # Filter by category_id with privacy protection
    if category_id is not None and str(category_id).strip() != "":
        try:
            cat_id_int = int(category_id)
        except (ValueError, TypeError):
            # Non-integer category filter yields zero results
            return Transaction.query.filter(sql.false()).paginate(
                page=page_num, per_page=per_page_num, error_out=False
            )

        accessible_cat = get_accessible_category(cat_id_int, user_id)
        if accessible_cat is None:
            # When an inaccessible category_id is supplied, return zero results
            # rather than silently removing or ignoring the filter.
            return Transaction.query.filter(sql.false()).paginate(
                page=page_num, per_page=per_page_num, error_out=False
            )

        query = query.filter(Transaction.category_id == cat_id_int)

    # Filter by date range (inclusive)
    parsed_start = parse_and_validate_date(start_date) if start_date else None
    parsed_end = parse_and_validate_date(end_date) if end_date else None
    validate_date_range(parsed_start, parsed_end)

    if parsed_start:
        query = query.filter(Transaction.transaction_date >= parsed_start)
    if parsed_end:
        query = query.filter(Transaction.transaction_date <= parsed_end)

    # Order using composite index (user_id, transaction_date)
    query = query.order_by(Transaction.transaction_date.desc(), Transaction.id.desc())

    return query.paginate(page=page_num, per_page=per_page_num, error_out=False)


def create_transaction(
    user_id: int,
    transaction_type: str,
    amount_raw: str | Decimal | int,
    category_id: int | str,
    transaction_date_raw: str | date,
    description: str | None = None,
) -> tuple[Transaction | None, str | None]:
    """
    Validate and persist a new Transaction.

    Returns:
        tuple[Transaction | None, str | None]: (transaction, None) on success,
                                               (None, error_message) on failure.
    """
    cleaned_type = (transaction_type or "").strip().upper()
    if cleaned_type not in VALID_TRANSACTION_TYPES:
        return None, "Transaction type must be 'INCOME' or 'EXPENSE'."

    try:
        amount = parse_and_validate_amount(amount_raw)
        tx_date = parse_and_validate_date(transaction_date_raw)
    except ValueError as err:
        return None, str(err)

    try:
        cat_id_int = int(category_id)
    except (ValueError, TypeError):
        return None, "Selected category is invalid or not accessible."

    category = get_accessible_category(cat_id_int, user_id)
    if category is None:
        return None, "Selected category is invalid or not accessible."

    try:
        validate_transaction_consistency(cleaned_type, category, user_id, amount)
    except ValueError as err:
        return None, str(err)

    cleaned_desc = (description or "").strip() or None
    if cleaned_desc and len(cleaned_desc) > 255:
        return None, "Description cannot exceed 255 characters."

    tx = Transaction(
        user_id=user_id,
        category_id=category.id,
        amount=amount,
        type=cleaned_type,
        transaction_date=tx_date,
        description=cleaned_desc,
    )

    db.session.add(tx)
    try:
        db.session.commit()
        return tx, None
    except (IntegrityError, DataError) as exc:
        db.session.rollback()
        logger.warning("Database constraint violation in create_transaction: %s", exc)
        return None, "Invalid transaction data or database constraint violation."
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.exception("Unexpected database error in create_transaction: %s", exc)
        return None, "A database error occurred while saving the transaction."


def update_transaction(
    transaction_id: int,
    user_id: int,
    transaction_type: str,
    amount_raw: str | Decimal | int,
    category_id: int | str,
    transaction_date_raw: str | date,
    description: str | None = None,
) -> tuple[Transaction | None, str | None]:
    """
    Update an existing transaction owned by user_id.

    Enforces ownership verification, category accessibility, type consistency,
    and precision validation. The transaction's user_id is never modified.

    Returns:
        tuple[Transaction | None, str | None]: (updated_transaction, None) on success,
                                               (None, error_message) on failure.
    """
    tx = Transaction.query.filter_by(id=transaction_id, user_id=user_id).first()
    if tx is None:
        return None, "Transaction not found."

    cleaned_type = (transaction_type or "").strip().upper()
    if cleaned_type not in VALID_TRANSACTION_TYPES:
        return None, "Transaction type must be 'INCOME' or 'EXPENSE'."

    try:
        amount = parse_and_validate_amount(amount_raw)
        tx_date = parse_and_validate_date(transaction_date_raw)
    except ValueError as err:
        return None, str(err)

    try:
        cat_id_int = int(category_id)
    except (ValueError, TypeError):
        return None, "Selected category is invalid or not accessible."

    category = get_accessible_category(cat_id_int, user_id)
    if category is None:
        return None, "Selected category is invalid or not accessible."

    try:
        validate_transaction_consistency(cleaned_type, category, user_id, amount)
    except ValueError as err:
        return None, str(err)

    cleaned_desc = (description or "").strip() or None
    if cleaned_desc and len(cleaned_desc) > 255:
        return None, "Description cannot exceed 255 characters."

    # Update fields (user_id is strictly preserved)
    tx.type = cleaned_type
    tx.amount = amount
    tx.category_id = category.id
    tx.transaction_date = tx_date
    tx.description = cleaned_desc

    try:
        db.session.commit()
        return tx, None
    except (IntegrityError, DataError) as exc:
        db.session.rollback()
        logger.warning("Database constraint violation in update_transaction: %s", exc)
        return None, "Invalid transaction data or database constraint violation."
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.exception("Unexpected database error in update_transaction: %s", exc)
        return None, "A database error occurred while updating the transaction."


def delete_transaction(transaction_id: int, user_id: int) -> tuple[bool, str | None]:
    """
    Delete a transaction owned by user_id.

    Returns:
        tuple[bool, str | None]: (True, None) on success,
                                 (False, error_message) on failure.
    """
    tx = Transaction.query.filter_by(id=transaction_id, user_id=user_id).first()
    if tx is None:
        return False, "Transaction not found."

    db.session.delete(tx)
    try:
        db.session.commit()
        return True, None
    except (IntegrityError, DataError) as exc:
        db.session.rollback()
        logger.warning("Database constraint violation in delete_transaction: %s", exc)
        return False, "Cannot delete transaction due to database constraints."
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.exception("Unexpected database error in delete_transaction: %s", exc)
        return False, "A database error occurred while deleting the transaction."
