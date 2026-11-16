from sqlalchemy.sql import func

from app.extensions import db


class User(db.Model):
    """
    User model representing an account holder in SpendWise.

    Enforces unique email identification and provides relationships to
    user-owned financial records.
    """
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), nullable=False, index=True)
    email = db.Column(db.String(120), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships:
    # Categories: passive_deletes=True delegates deletion cleanup to the database
    # schema (ON DELETE CASCADE), avoiding ORM delete-orphan cascading so that
    # RESTRICT checks on dependent financial records are preserved.
    categories = db.relationship(
        "Category",
        back_populates="user",
        passive_deletes=True,
    )

    # Transactions & Budgets: ORM delete-orphan cascades apply to clean up
    # user records when the user account is deleted.
    transactions = db.relationship(
        "Transaction",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    budgets = db.relationship(
        "Budget",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} username='{self.username}'>"
