from flask import Flask

from app.routes.main import main_bp


def register_blueprints(app: Flask) -> None:
    """Register all application Blueprints with the Flask app."""
    app.register_blueprint(main_bp)
