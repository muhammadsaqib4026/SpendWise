import os


def _normalize_database_url(url: str) -> str:
    """Ensure standard postgresql:// scheme for SQLAlchemy compatibility."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    return url


class Config:
    """
    Base configuration shared by all environments.

    SECRET_KEY and DATABASE_URL are loaded from environment variables so
    that credentials are never hardcoded into source code or committed to
    version control.

    SQLALCHEMY_TRACK_MODIFICATIONS is disabled because it adds per-object
    change tracking overhead and has been deprecated by Flask-SQLAlchemy.
    It would emit a warning if left unset, so we explicitly set it False.
    """
    SECRET_KEY: str = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")
    SQLALCHEMY_DATABASE_URI: str = _normalize_database_url(os.environ.get("DATABASE_URL", ""))
    SQLALCHEMY_TRACK_MODIFICATIONS: bool = False
    TESTING: bool = False

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    # SESSION_COOKIE_SECURE must be False for local HTTP development and True for production HTTPS
    SESSION_COOKIE_SECURE: bool = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() in ("true", "1")

    # CSRF Protection
    WTF_CSRF_ENABLED: bool = True
    WTF_CSRF_TIME_LIMIT: int = 3600  # 1 hour expiration


class DevelopmentConfig(Config):
    """
    Development configuration.

    DEBUG mode enables the interactive debugger and automatic reloader.
    """
    DEBUG: bool = True
    SQLALCHEMY_DATABASE_URI: str = _normalize_database_url(
        os.environ.get("LOCAL_DATABASE_URL", "")
    )

class ProductionConfig(Config):
    """
    Production configuration for cloud deployments (e.g. Render, Neon).
    """
    DEBUG: bool = False
    SECRET_KEY: str = os.environ.get("SECRET_KEY", "")

class TestingConfig(Config):
    """
    Testing configuration.

    An in-memory SQLite database is used so that tests run without any
    external infrastructure (no PostgreSQL server required).

    IMPORTANT — SQLite and PostgreSQL are not identical:
      - PostgreSQL enforces column types strictly; SQLite is loosely typed.
      - PostgreSQL supports RETURNING clauses and advisory locks; SQLite does not.
      - String comparisons are case-sensitive in PostgreSQL, case-insensitive
        in SQLite for ASCII characters by default.
      - JSON column behaviour, array types, and certain constraints differ.
    Any query that relies on PostgreSQL-specific features must be tested
    against a real PostgreSQL instance before going to production.

    SQLALCHEMY_DATABASE_URI uses "sqlite://" (double-slash, no path) for a
    pure in-memory database that is automatically discarded at session end.
    """
    TESTING: bool = True
    DEBUG: bool = True
    SQLALCHEMY_DATABASE_URI: str = "sqlite://"
    SESSION_COOKIE_SECURE: bool = False
    WTF_CSRF_ENABLED: bool = True


config_by_name: dict[str, type[Config]] = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
