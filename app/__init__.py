from flask import Flask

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
    app = Flask(__name__)
    app.config.from_object(config_by_name[config_name])

    init_extensions(app)
    register_blueprints(app)

    return app
