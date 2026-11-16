import re
from urllib.parse import urlsplit
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.user import User

# Pre-computed dummy hash used to equalize execution time when an email
# is not found in the database, preventing timing side-channel attacks.
_DUMMY_PASSWORD_HASH = generate_password_hash("SpendWiseTimingEqualizerDummyString2026")

# Basic RFC 5322 compatible regex for email format validation
_EMAIL_REGEX = re.compile(r"^[\w\.\+\-]+@[a-zA-Z0-9\-]+\.[a-zA-Z0-9\-\.]+$")


def is_safe_redirect_url(target: str | None) -> bool:
    """
    Validate redirect targets using urllib.parse.urlsplit to defend against open redirects.

    Rejects:
      - None or empty targets
      - Targets with network locations (external domains like 'https://evil.com')
      - Protocol-relative URLs (e.g., '//evil.com' or '/\\evil.com')
      - Targets that do not start with a single forward slash
    """
    if not target:
        return False

    # Prevent protocol-relative bypasses
    if target.startswith("//") or target.startswith("/\\"):
        return False

    split_target = urlsplit(target)

    # Must not contain a scheme or netloc (must be purely a relative path)
    if split_target.scheme or split_target.netloc:
        return False

    # Must be a relative path starting with '/'
    return target.startswith("/")


def register_user(
    username: str,
    email: str,
    password: str,
) -> tuple[User | None, str | None]:
    """
    Validate input, hash password, and register a new User.

    Returns:
        tuple[User | None, str | None]: (created_user, None) on success,
                                        (None, error_message) on failure.
    """
    cleaned_username = (username or "").strip()
    cleaned_email = (email or "").strip().lower()

    # Field presence and format validation
    if not cleaned_username or not cleaned_email or not password:
        return None, "All fields (username, email, password) are required."

    if len(cleaned_username) < 3 or len(cleaned_username) > 50:
        return None, "Username must be between 3 and 50 characters."

    if not _EMAIL_REGEX.match(cleaned_email) or len(cleaned_email) > 120:
        return None, "Please provide a valid email address."

    if len(password) < 8:
        return None, "Password must be at least 8 characters long."

    # Pre-check for duplicate email
    if User.query.filter_by(email=cleaned_email).first() is not None:
        return None, "An account with this email already exists."

    user = User(username=cleaned_username, email=cleaned_email)
    user.set_password(password)

    db.session.add(user)
    try:
        db.session.commit()
        return user, None
    except IntegrityError:
        # Handles concurrent duplicate-email registration attempts gracefully
        db.session.rollback()
        return None, "An account with this email already exists."


def authenticate_user(
    email: str,
    password: str,
) -> tuple[User | None, str | None]:
    """
    Authenticate a user by email and plaintext password.

    Uses generic error responses and dummy hash verification to prevent
    account enumeration and timing side-channel leaks.

    Returns:
        tuple[User | None, str | None]: (user, None) on success,
                                        (None, "Invalid email or password.") on failure.
    """
    cleaned_email = (email or "").strip().lower()

    if not cleaned_email or not password:
        return None, "Invalid email or password."

    user = User.query.filter_by(email=cleaned_email).first()

    if user is None:
        # Perform dummy hash verification so response time is consistent
        # regardless of whether the email exists.
        check_password_hash(_DUMMY_PASSWORD_HASH, password)
        return None, "Invalid email or password."

    if not user.check_password(password):
        return None, "Invalid email or password."

    return user, None
