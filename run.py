"""
Development entry point for the SpendWise application.

Usage:
    python run.py

This file is for local development only.
In production, the application should be served by a WSGI server
such as Gunicorn, with the FLASK_ENV environment variable set appropriately.
"""
from app import create_app

app = create_app("development")

if __name__ == "__main__":
    app.run()
