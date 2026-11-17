"""
Category Seed Service for SpendWise.

Provides an idempotent seeding mechanism for system-wide default categories
(user_id=None) for income and expenses.
"""
import logging
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.category import Category

logger = logging.getLogger(__name__)

# Standard system-wide default categories
DEFAULT_CATEGORIES: tuple[dict[str, str], ...] = (
    # Expense categories
    {"name": "Groceries", "type": "EXPENSE"},
    {"name": "Housing & Rent", "type": "EXPENSE"},
    {"name": "Utilities", "type": "EXPENSE"},
    {"name": "Transportation", "type": "EXPENSE"},
    {"name": "Dining Out", "type": "EXPENSE"},
    {"name": "Healthcare", "type": "EXPENSE"},
    {"name": "Entertainment", "type": "EXPENSE"},
    {"name": "Miscellaneous", "type": "EXPENSE"},
    # Income categories
    {"name": "Salary", "type": "INCOME"},
    {"name": "Freelance", "type": "INCOME"},
    {"name": "Investments", "type": "INCOME"},
    {"name": "Gifts", "type": "INCOME"},
    {"name": "Other Income", "type": "INCOME"},
)


def seed_default_categories() -> dict:
    """
    Seed system-wide default categories into the database.

    Guarantees:
      - Idempotent: safe to run multiple times without creating duplicates.
      - System-wide scope: all default categories have user_id=None.
      - Non-destructive: does not modify, delete, or reassign user-created categories.
      - Transaction safety: commits on success; rolls back on database failure.

    Returns:
        dict: Summary of operations containing:
            - created (int): Number of newly inserted categories.
            - existing (int): Number of categories already present.
            - total (int): Total expected default categories.
            - categories_created (list[str]): Names of categories inserted.
            - success (bool): True if the operation succeeded, False otherwise.
            - error (str | None): Error message if an exception occurred.
    """
    summary = {
        "created": 0,
        "existing": 0,
        "total": len(DEFAULT_CATEGORIES),
        "categories_created": [],
        "success": False,
        "error": None,
    }

    try:
        # Query existing system categories (user_id IS NULL)
        existing_system_categories = Category.query.filter(
            Category.user_id.is_(None)
        ).all()

        existing_lookup = {
            (cat.name, cat.type) for cat in existing_system_categories
        }

        new_categories = []
        for cat_def in DEFAULT_CATEGORIES:
            key = (cat_def["name"], cat_def["type"])
            if key in existing_lookup:
                summary["existing"] += 1
            else:
                new_cat = Category(
                    name=cat_def["name"],
                    type=cat_def["type"],
                    user_id=None,
                )
                db.session.add(new_cat)
                new_categories.append(new_cat)
                summary["created"] += 1
                summary["categories_created"].append(f"{new_cat.name} ({new_cat.type})")

        if new_categories:
            db.session.commit()
            logger.info(
                "Seeded %d new default categories (%d already existed).",
                summary["created"],
                summary["existing"],
            )
        else:
            logger.info(
                "All %d default categories already exist; no new records inserted.",
                summary["existing"],
            )

        summary["success"] = True
        return summary

    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Failed to seed default categories: %s", exc)
        summary["success"] = False
        summary["error"] = f"Database error during category seeding: {exc}"
        return summary
