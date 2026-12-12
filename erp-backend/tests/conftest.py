"""Test fixtures and pre-migration database safety guards for Gate 1A."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from sqlalchemy import text
from app import create_app, validate_disposable_test_db_url
from extensions import db
from flask_migrate import upgrade


@contextmanager
def disposable_mysql_app():
    """Yield an isolated Flask app bound strictly to TEST_DATABASE_URL after SELECT DATABASE() check."""
    test_db_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not test_db_url:
        raise RuntimeError("TEST_DATABASE_URL is not set.")

    expected_db = validate_disposable_test_db_url(
        test_db_url,
        env_db_user=os.getenv("DB_USER"),
    )

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": test_db_url,
        }
    )

    with app.app_context():
        active_db = db.session.execute(text("SELECT DATABASE();")).scalar()
        if active_db != expected_db:
            raise RuntimeError(
                f"Refusing migrations: SELECT DATABASE() returned {active_db!r}, expected {expected_db!r}."
            )
        upgrade()
        yield app
        db.session.remove()
