from sqlalchemy import CheckConstraint, Index, text
from sqlalchemy.sql import func

from app.extensions import db


class Category(db.Model):
    """
    Category model classifying financial transactions and budgets.

    Supports both system-wide default categories (user_id IS NULL) and
    user-specific custom categories (user_id IS NOT NULL).
    """
    __tablename__ = "categories"

    __table_args__ = (
        CheckConstraint(
            "type IN ('INCOME', 'EXPENSE')",
            name="ck_category_type",
        ),
        # Partial unique index for user-defined custom categories:
        Index(
            "uq_category_user_custom",
            "user_id",
            "name",
            "type",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
            sqlite_where=text("user_id IS NOT NULL"),
        ),
        # Partial unique index for system default categories:
        Index(
            "uq_category_system_default",
            "name",
            "type",
            unique=True,
            postgresql_where=text("user_id IS NULL"),
            sqlite_where=text("user_id IS NULL"),
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = db.Column(db.String(50), nullable=False)
    type = db.Column(db.String(10), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships
    user = db.relationship("User", back_populates="categories")
    transactions = db.relationship("Transaction", back_populates="category")
    budgets = db.relationship("Budget", back_populates="category")

    def is_accessible_by(self, user_id: int | None) -> bool:
        """
        Check if a category is accessible by a given user.

        System categories (user_id IS NULL) are accessible by all users.
        Custom categories are accessible only by the owner.
        """
        return self.user_id is None or self.user_id == user_id

    def __repr__(self) -> str:
        owner = f"user_id={self.user_id}" if self.user_id else "system"
        return f"<Category id={self.id} name='{self.name}' type='{self.type}' owner={owner}>"


def validate_category_access(category: Category, user_id: int | None) -> None:
    """
    Service-layer validation to verify category accessibility.

    Raises:
        ValueError: If the category belongs to another user.
    """
    if not category.is_accessible_by(user_id):
        raise ValueError(f"Category {category.id} is not accessible by user {user_id}.")
