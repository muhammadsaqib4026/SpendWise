from flask import Flask

from app.routes.auth import auth_bp
from app.routes.main import main_bp


def register_blueprints(app: Flask) -> None:
    """Register all application Blueprints with the Flask app."""
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
