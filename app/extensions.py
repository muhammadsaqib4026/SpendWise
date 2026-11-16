from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

# ---------------------------------------------------------------------------
# Extension instances are created here at module level but NOT yet bound to
# any Flask application.  Binding happens inside create_app() via
# .init_app(app).  This two-phase initialisation is the standard pattern for
# supporting the Application Factory and prevents circular imports between
# this module and the models package (which will import `db` directly).
#
# Future extensions (Flask-Login, Flask-WTF) will be added here as each
# milestone introduces them.
# ---------------------------------------------------------------------------

db = SQLAlchemy()
migrate = Migrate()


def init_extensions(app: Flask) -> None:
    """Bind all Flask extensions to the application instance."""
    db.init_app(app)
    migrate.init_app(app, db)
