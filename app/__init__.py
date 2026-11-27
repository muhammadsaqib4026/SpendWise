from flask import Flask

from app.cli import register_cli_commands
from app.config import config_by_name
from app.extensions import init_extensions
from app.routes import register_blueprints


def create_app(config_name: str = "development") -> Flask:
    """
    Application factory.

    Creating the app object inside a function (rather than at module
    level) means tests can spin up multiple isolated instances, each
    with their own configuration, without state leaking between them.
    """
    flask_app = Flask(__name__)
    flask_app.config.from_object(config_by_name[config_name])
    if config_name == "production" and not flask_app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be set in production.")
    init_extensions(flask_app)

    # Register models so SQLAlchemy metadata is aware of all tables
    from . import models  # noqa: F401

    register_blueprints(flask_app)
    register_cli_commands(flask_app)

    return flask_app
