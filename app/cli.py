"""
Command-Line Interface (CLI) commands for SpendWise.

Registers custom administrative and operational commands with Flask CLI.
"""
import click
from flask import Flask

from app.services.category_seed_service import seed_default_categories


def register_cli_commands(app: Flask) -> None:
    """
    Register custom CLI commands with the Flask application instance.

    These commands are accessible via the `flask` command runner, e.g.:
        flask seed-categories
    """

    @app.cli.command("seed-categories")
    def seed_categories_command() -> None:
        """Seed system-wide default categories for income and expenses."""
        click.echo("Seeding system-wide default categories...")
        result = seed_default_categories()

        if not result["success"]:
            click.secho(f"Error: {result['error']}", fg="red", err=True)
            raise click.Abort()

        created = result["created"]
        existing = result["existing"]
        total = result["total"]

        if created > 0:
            click.secho(
                f"Successfully created {created} default categories ({existing} already existed, {total} total).",
                fg="green",
            )
            for item in result["categories_created"]:
                click.echo(f"  + {item}")
        else:
            click.secho(
                f"All {existing} default categories already exist in database. No new records inserted.",
                fg="cyan",
            )
