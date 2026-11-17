"""
Unit and Integration tests for Category Seeding Service and CLI command.

Verifies:
  1. Initial seeding creates all 13 proposed default categories (8 expense, 5 income).
  2. All seeded default categories have user_id=None (system-wide).
  3. All categories use valid types ('EXPENSE' and 'INCOME').
  4. Running the seeder multiple times is idempotent and creates zero duplicates.
  5. Existing user-created custom categories remain untouched.
  6. The `flask seed-categories` CLI command executes successfully and idempotently.
  7. Multiple distinct users can access the same system categories via get_accessible_categories().
  8. Database errors trigger rollback and return an error summary.
"""
from unittest.mock import patch
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.category import Category
from app.models.user import User
from app.services.auth_service import register_user
from app.services.category_seed_service import (
    DEFAULT_CATEGORIES,
    seed_default_categories,
)
from app.services.transaction_service import get_accessible_categories


EXPENSE_CATEGORY_NAMES = {
    "Groceries",
    "Housing & Rent",
    "Utilities",
    "Transportation",
    "Dining Out",
    "Healthcare",
    "Entertainment",
    "Miscellaneous",
}

INCOME_CATEGORY_NAMES = {
    "Salary",
    "Freelance",
    "Investments",
    "Gifts",
    "Other Income",
}


def test_initial_seeding_creates_all_proposed_default_categories(app, db):
    """Initial seeding creates all 13 proposed default categories."""
    assert Category.query.count() == 0

    result = seed_default_categories()

    assert result["success"] is True
    assert result["created"] == 13
    assert result["existing"] == 0
    assert result["total"] == 13
    assert len(result["categories_created"]) == 13

    # Check database count
    system_cats = Category.query.filter(Category.user_id.is_(None)).all()
    assert len(system_cats) == 13

    # Verify expected names and types
    created_expenses = {c.name for c in system_cats if c.type == "EXPENSE"}
    created_incomes = {c.name for c in system_cats if c.type == "INCOME"}

    assert created_expenses == EXPENSE_CATEGORY_NAMES
    assert created_incomes == INCOME_CATEGORY_NAMES


def test_all_seeded_categories_have_null_user_id(app, db):
    """All seeded default categories must have user_id=None (system-wide)."""
    seed_default_categories()

    system_cats = Category.query.all()
    assert len(system_cats) == 13
    for cat in system_cats:
        assert cat.user_id is None
        assert cat.is_accessible_by(user_id=1) is True
        assert cat.is_accessible_by(user_id=999) is True


def test_seeded_categories_use_valid_types(app, db):
    """Both income and expense categories must use valid model type values ('EXPENSE', 'INCOME')."""
    seed_default_categories()

    system_cats = Category.query.all()
    expense_count = sum(1 for c in system_cats if c.type == "EXPENSE")
    income_count = sum(1 for c in system_cats if c.type == "INCOME")

    assert expense_count == 8
    assert income_count == 5
    for cat in system_cats:
        assert cat.type in ("EXPENSE", "INCOME")


def test_seeding_twice_creates_no_duplicates(app, db):
    """Running seed_default_categories() multiple times must be strictly idempotent."""
    res1 = seed_default_categories()
    assert res1["success"] is True
    assert res1["created"] == 13
    assert res1["existing"] == 0
    assert Category.query.count() == 13

    # Second invocation
    res2 = seed_default_categories()
    assert res2["success"] is True
    assert res2["created"] == 0
    assert res2["existing"] == 13
    assert len(res2["categories_created"]) == 0
    assert Category.query.count() == 13

    # Third invocation
    res3 = seed_default_categories()
    assert res3["created"] == 0
    assert res3["existing"] == 13
    assert Category.query.count() == 13


def test_seeding_preserves_user_created_categories(app, db):
    """Seeding must not modify, delete, or duplicate user-owned categories."""
    user, _ = register_user("testuser", "testuser@example.com", "Password123")
    assert user is not None

    # Pre-existing user custom category
    custom_cat = Category(name="Crypto Staking", type="INCOME", user_id=user.id)
    db.session.add(custom_cat)
    db.session.commit()

    # Also pre-seed a user category that has the same name as a default category
    duplicate_name_user_cat = Category(name="Groceries", type="EXPENSE", user_id=user.id)
    db.session.add(duplicate_name_user_cat)
    db.session.commit()

    assert Category.query.count() == 2

    # Run seeder
    result = seed_default_categories()
    assert result["success"] is True
    assert result["created"] == 13

    # Verify user categories are untouched
    user_cats = Category.query.filter_by(user_id=user.id).all()
    assert len(user_cats) == 2
    user_cat_names = {c.name for c in user_cats}
    assert "Crypto Staking" in user_cat_names
    assert "Groceries" in user_cat_names

    # Total categories = 13 system + 2 user = 15
    assert Category.query.count() == 15

    # Re-run seeder: nothing added
    result2 = seed_default_categories()
    assert result2["created"] == 0
    assert Category.query.count() == 15


def test_seed_categories_cli_command(app):
    """The `flask seed-categories` CLI command runs successfully and idempotently."""
    runner = app.test_cli_runner()

    # First execution: seeds categories
    result1 = runner.invoke(args=["seed-categories"])
    assert result1.exit_code == 0
    assert "Seeding system-wide default categories..." in result1.output
    assert "Successfully created 13 default categories" in result1.output
    assert "Groceries (EXPENSE)" in result1.output
    assert "Salary (INCOME)" in result1.output

    # Second execution: idempotent no-op
    result2 = runner.invoke(args=["seed-categories"])
    assert result2.exit_code == 0
    assert "All 13 default categories already exist in database" in result2.output


def test_multiple_users_retrieve_same_system_categories(app, db):
    """Multiple users can retrieve the exact same system categories through get_accessible_categories()."""
    seed_default_categories()

    user_a, _ = register_user("usera", "usera@example.com", "Password123")
    user_b, _ = register_user("userb", "userb@example.com", "Password123")

    cats_a = get_accessible_categories(user_a.id)
    cats_b = get_accessible_categories(user_b.id)

    assert len(cats_a) == 13
    assert len(cats_b) == 13
    assert [c.name for c in cats_a] == [c.name for c in cats_b]

    # If User A adds a private custom category
    custom_a = Category(name="Vintage Watches", type="EXPENSE", user_id=user_a.id)
    db.session.add(custom_a)
    db.session.commit()

    # User A sees 14, User B still sees 13
    assert len(get_accessible_categories(user_a.id)) == 14
    assert len(get_accessible_categories(user_b.id)) == 13


def test_seed_default_categories_rollback_on_database_error(app, db):
    """If a database exception occurs, the transaction is rolled back and an error summary is returned."""
    with patch("app.services.category_seed_service.db.session.commit", side_effect=SQLAlchemyError("Simulated DB connection drop")):
        result = seed_default_categories()

        assert result["success"] is False
        assert result["error"] is not None
        assert "Database error during category seeding" in result["error"]

    # Confirm nothing was committed
    assert Category.query.count() == 0
