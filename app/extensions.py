from flask import Flask

# ---------------------------------------------------------------------------
# Extension instances are defined here but intentionally NOT bound to any
# Flask app yet.  They are initialised inside create_app() via .init_app(app)
# to avoid circular imports and to support the Application Factory pattern.
#
# Future extensions (SQLAlchemy, Flask-Migrate, Flask-Login, Flask-WTF)
# will be added here as each milestone introduces them.
# ---------------------------------------------------------------------------


def init_extensions(app: Flask) -> None:
    """Bind all Flask extensions to the application instance."""
    # Placeholder — extensions will be registered here in later milestones.
    pass
