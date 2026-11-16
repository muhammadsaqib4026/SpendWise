from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.services.auth_service import (
    authenticate_user,
    is_safe_redirect_url,
    register_user,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Handle new user registration."""
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        username = request.form.get("username")
        email = request.form.get("email")
        password = request.form.get("password")

        user, error = register_user(username, email, password)
        if error:
            flash(error, "danger")
            return render_template("auth/register.html", username=username, email=email), 400

        flash("Registration successful. Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Handle user login and establish a secure session."""
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        email = request.form.get("email")
        password = request.form.get("password")

        user, error = authenticate_user(email, password)
        if error:
            flash(error, "danger")
            return render_template("auth/login.html", email=email), 401

        login_user(user)

        # Validate redirect target to prevent open redirect vulnerabilities
        next_page = request.args.get("next")
        if not is_safe_redirect_url(next_page):
            next_page = url_for("main.dashboard")

        flash(f"Welcome back, {user.username}!", "success")
        return redirect(next_page)

    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """
    Handle user logout (POST-only and CSRF-protected).

    Clears the authenticated user's session and redirects to the login page.
    """
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
