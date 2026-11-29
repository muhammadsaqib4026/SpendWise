"""
SpendWise — Vercel Production Entry Point

Exposes the production WSGI Flask application callable for Vercel Functions.
Vercel automatically detects this root-level entry point and routes incoming
web requests to the `app` instance using its native Flask framework preset.
"""
from app import create_app

app = create_app("production")
