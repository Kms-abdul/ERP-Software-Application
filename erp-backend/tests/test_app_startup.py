"""Regression tests for application initialization and test DB isolation (Gate 1A)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


class TestAppStartup(unittest.TestCase):
    def test_production_wsgi_startup_in_isolated_process(self):
        script = (
            "import os, sys; "
            f"sys.path.insert(0, {BACKEND_DIR!r}); "
            "os.environ['ENV']='production'; "
            "os.environ['SECRET_KEY']='x'*40; "
            "os.environ['CORS_ALLOWED_ORIGINS']='https://erp.example.com'; "
            "os.environ['DB_HOST']='127.0.0.1'; "
            "os.environ['DB_PORT']='3306'; "
            "os.environ['DB_NAME']='prod_sim'; "
            "os.environ['DB_USER']='prod_u'; "
            "os.environ['DB_PASSWORD']='prod_pw'; "
            "import wsgi; "
            "assert wsgi.app.config['SQLALCHEMY_DATABASE_URI'] == "
            "'mysql+pymysql://prod_u:prod_pw@127.0.0.1:3306/prod_sim'"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    def test_flask_cli_no_arg_create_app_startup(self):
        script = (
            "import os, sys; "
            f"sys.path.insert(0, {BACKEND_DIR!r}); "
            "os.environ['ENV']='development'; "
            "os.environ['DB_HOST']=''; "
            "from app import create_app; "
            "app = create_app(); "
            "assert app is not None and 'SQLALCHEMY_DATABASE_URI' in app.config"
        )
        with tempfile.TemporaryDirectory() as tmp:
            # Avoid reading developer .env by testing in an env without DB_HOST while verifying create_app()
            proc = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmp,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    def test_test_config_bypasses_dotenv_and_accepts_disposable_test_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = os.path.join(tmp, ".env")
            with open(env_path, "w", encoding="utf-8") as fh:
                fh.write("DB_NAME=mshifzedu_prod\nDB_USER=root\n")
            script = (
                "import os, sys; "
                f"sys.path.insert(0, {BACKEND_DIR!r}); "
                "import app as app_mod; "
                f"app_mod.basedir = {tmp!r}; "
                "os.environ.pop('DB_NAME', None); "
                "a = app_mod.create_app({"
                "'TESTING': True, "
                "'SQLALCHEMY_DATABASE_URI': 'mysql+pymysql://test_u:pw@127.0.0.1:3306/mshifzedu_test'"
                "}); "
                "assert os.getenv('DB_NAME') is None; "
                "assert a.config['SQLALCHEMY_DATABASE_URI'].endswith('/mshifzedu_test')"
            )
            proc = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmp,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    def test_fail_closed_rejects_prod_or_staging_uris(self):
        from app import create_app

        bad_uris = [
            "mysql+pymysql://test_u:pw@127.0.0.1:3306/mshifzedu",
            "mysql+pymysql://test_u:pw@127.0.0.1:3306/mshifzedu_prod",
            "mysql+pymysql://test_u:pw@127.0.0.1:3306/staging_db",
            "mysql+pymysql://root:pw@127.0.0.1:3306/mshifzedu_test",
            "sqlite:///erp.db",
        ]
        for uri in bad_uris:
            with self.assertRaises(RuntimeError):
                create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": uri})
        with self.assertRaises(RuntimeError):
            create_app(
                {"TESTING": False, "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://test_u:pw@127.0.0.1:3306/mshifzedu_test"}
            )


if __name__ == "__main__":
    unittest.main()
