from flask_login import UserMixin
from sqlalchemy.sql import func
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db


class User(UserMixin, db.Model):
    """
    User model representing an account holder in SpendWise.

    Enforces unique email identification, integrates with Flask-Login via UserMixin,
    and encapsulates password hashing/verification using Werkzeug utilities.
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

    def set_password(self, password: str) -> None:
        """Hash and set the user's password using Werkzeug security utilities."""
        if not password:
            raise ValueError("Password must not be empty.")
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Verify the given plaintext password against the stored password hash."""
        if not self.password_hash or not password:
            return False
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        return f"<User id={self.id} username='{self.username}'>"
