from decimal import Decimal
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.orm import validates
from sqlalchemy.sql import func

from app.extensions import db
from app.models.category import Category, validate_category_access


class Budget(db.Model):
    """
    Budget model defining monthly spending limits per expense category.

    Restricted strictly to EXPENSE categories. Enforces a unique budget per
    user, category, month, and year.
    """
    __tablename__ = "budgets"

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_budget_positive_amount"),
        CheckConstraint("month BETWEEN 1 AND 12", name="ck_budget_valid_month"),
        CheckConstraint("year >= 2000", name="ck_budget_valid_year"),
        # Unique constraint prevents duplicate budgets for the same category in the same month.
        # Since user_id is the leftmost column, standalone queries on user_id
        # are also efficiently served by this index, avoiding a redundant index.
        UniqueConstraint(
            "user_id",
            "category_id",
            "month",
            "year",
            name="uq_budget_user_category_period",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    month = db.Column(db.SmallInteger, nullable=False)
    year = db.Column(db.SmallInteger, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships
    user = db.relationship("User", back_populates="budgets")
    category = db.relationship("Category", back_populates="budgets")

    @validates("category")
    def _validate_category(self, key: str, category: Category | None) -> Category | None:
        """
        Supplementary in-memory validation when assigning a Category instance.

        NOTE: Explicit service-layer validation (validate_budget_consistency)
        is the primary defense mechanism. @validates protects Python attribute
        assignments but does not intercept raw SQL or bulk insertions.
        """
        if category is not None:
            if category.type != "EXPENSE":
                raise ValueError(
                    f"Budgets can only be set for EXPENSE categories, but '{category.name}' is '{category.type}'."
                )
            if self.user_id is not None and not category.is_accessible_by(self.user_id):
                raise ValueError(
                    f"Category '{category.name}' is not accessible by user {self.user_id}."
                )
        return category

    def __repr__(self) -> str:
        return f"<Budget id={self.id} category_id={self.category_id} amount={self.amount} period={self.month}/{self.year}>"


def validate_budget_consistency(
    category: Category,
    user_id: int,
    amount: Decimal | None = None,
) -> None:
    """
    Primary service-layer validation function for budgets.

    Verifies category accessibility, expense type requirement, and amount positivity.
    """
    validate_category_access(category, user_id)

    if category.type != "EXPENSE":
        raise ValueError("Budgets can only be created for EXPENSE categories.")

    if amount is not None and amount <= 0:
        raise ValueError("Budget amount must be strictly greater than zero.")
