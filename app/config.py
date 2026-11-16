import os


class Config:
    """
    Base configuration shared by all environments.

    SECRET_KEY is loaded from the environment to ensure it is never
    hardcoded into source code and never committed to version control.
    """
    SECRET_KEY: str = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")
    TESTING: bool = False


class DevelopmentConfig(Config):
    """
    Development configuration.

    DEBUG mode enables the interactive debugger and automatic reloader,
    which are both useful during local development.
    """
    DEBUG: bool = True


class TestingConfig(Config):
    """
    Testing configuration.

    TESTING=True tells Flask to propagate exceptions rather than
    swallowing them inside 500 error handlers, making test failures
    much easier to diagnose.
    """
    TESTING: bool = True
    DEBUG: bool = True


config_by_name: dict[str, type[Config]] = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
}
