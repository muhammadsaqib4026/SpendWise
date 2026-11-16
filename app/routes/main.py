from flask import Blueprint, jsonify

main_bp = Blueprint("main", __name__)


@main_bp.route("/health")
def health_check():
    """
    Health-check endpoint.

    Returns a simple JSON response indicating the application is running.
    Useful for verifying the server is reachable during development and
    deployment.
    """
    return jsonify({"status": "ok"}), 200
