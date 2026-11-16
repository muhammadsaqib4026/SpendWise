from decimal import Decimal
from sqlalchemy import CheckConstraint, Index
from sqlalchemy.orm import validates
from sqlalchemy.sql import func

from app.extensions import db
from app.models.category import Category, validate_category_access


class Transaction(db.Model):
    """
    Transaction model recording financial inflows (INCOME) and outflows (EXPENSE).

    Monetary amounts are stored using Numeric(12, 2) and mapped to Python Decimal.
    """
    __tablename__ = "transactions"

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transaction_positive_amount"),
        CheckConstraint(
            "type IN ('INCOME', 'EXPENSE')",
            name="ck_transaction_type",
        ),
        # Composite index for tenant-scoped date queries and monthly filtering.
        # Since user_id is the leftmost column, standalone queries on user_id
        # are also efficiently served by this index, avoiding a redundant index.
        Index("ix_transactions_user_date", "user_id", "transaction_date"),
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
    type = db.Column(db.String(10), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    transaction_date = db.Column(db.Date, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships
    user = db.relationship("User", back_populates="transactions")
    category = db.relationship("Category", back_populates="transactions")

    @validates("category")
    def _validate_category(self, key: str, category: Category | None) -> Category | None:
        """
        Supplementary in-memory validation when assigning a Category instance.

        NOTE: Explicit service-layer validation (validate_transaction_consistency)
        is the primary defense mechanism. @validates protects Python attribute
        assignments but does not intercept raw SQL or bulk insertions.
        """
        if category is not None:
            if self.type and category.type != self.type:
                raise ValueError(
                    f"Transaction type '{self.type}' cannot use category '{category.name}' of type '{category.type}'."
                )
            if self.user_id is not None and not category.is_accessible_by(self.user_id):
                raise ValueError(
                    f"Category '{category.name}' is not accessible by user {self.user_id}."
                )
        return category

    def __repr__(self) -> str:
        return f"<Transaction id={self.id} type='{self.type}' amount={self.amount} date={self.transaction_date}>"


def validate_transaction_consistency(
    transaction_type: str,
    category: Category,
    user_id: int,
    amount: Decimal | None = None,
) -> None:
    """
    Primary service-layer validation function for transactions.

    Verifies category accessibility, category type compatibility, and amount positivity.
    """
    validate_category_access(category, user_id)

    if category.type != transaction_type:
        raise ValueError(
            f"Transaction type '{transaction_type}' does not match category type '{category.type}'."
        )

    if amount is not None and amount <= 0:
        raise ValueError("Transaction amount must be strictly greater than zero.")
