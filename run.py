"""
Development entry point for the SpendWise application.

Usage:
    python run.py

`load_dotenv()` is called before create_app() so that any variables defined
in the local `.env` file (DATABASE_URL, SECRET_KEY, etc.) are available in
`os.environ` when config.py reads them.  This call is intentionally placed
only in this development entry point, not inside create_app() itself, to
keep the application factory free of environment-loading side effects and
portable to production WSGI servers (Gunicorn, uWSGI) which manage their
own environment injection.

This file is for local development only.  In production, the application
should be served by a WSGI server with environment variables injected by
the host platform (systemd, Docker, cloud run environment, etc.).
"""
from dotenv import load_dotenv

load_dotenv()  # Reads .env from the project root into os.environ

from app import create_app  # noqa: E402  (import after load_dotenv is intentional)

app = create_app("development")

if __name__ == "__main__":
    app.run()
