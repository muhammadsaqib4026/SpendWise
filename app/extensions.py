from flask import Flask
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

# ---------------------------------------------------------------------------
# Extension instances are created here at module level but NOT yet bound to
# any Flask application.  Binding happens inside create_app() via
# .init_app(app).  This two-phase initialisation is the standard pattern for
# supporting the Application Factory and prevents circular imports between
# this module and the models package (which will import `db` directly).
# ---------------------------------------------------------------------------

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()


@login_manager.user_loader
def load_user(user_id: str):
    """
    Load user by primary key for Flask-Login.

    Handles non-integer and malformed user IDs safely to prevent unhandled
    exceptions during session deserialization.
    """
    try:
        user_pk = int(user_id)
    except (ValueError, TypeError):
        return None

    # Deferred import prevents circular dependency at application bootstrap
    from app.models.user import User

    return db.session.get(User, user_pk)


def init_extensions(app: Flask) -> None:
    """Bind all Flask extensions to the application instance."""
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "warning"
    # Strong session protection verifies IP/User-Agent consistency to guard
    # against session tampering (does NOT rotate session ID automatically).
    login_manager.session_protection = "strong"
