#pyre-ignore[import]
#pyre-ignore[16]
from flask import Flask, request, jsonify, send_from_directory # Force Reload
from flask_cors import CORS
from dotenv import load_dotenv
from flask_migrate import Migrate 
from extensions import db, limiter, cache
import os
import logging
from sqlalchemy.engine.url import make_url

# -----------------------------
# EXTENSIONS
# -----------------------------
from extensions import db
migrate = Migrate()
# -----------------------------
# BLUEPRINTS
# -----------------------------
from routes.auth_routes import bp as auth_bp
from routes.student_routes import bp as student_bp
from routes.fee_master_routes import bp as fee_master_bp
from routes.fee_transaction_routes import bp as fee_transaction_bp
from routes.attendance_routes import bp as attendance_bp
from routes.report_routes import bp as report_bp
from routes.org_routes import bp as org_bp
from routes.academic_routes import bp as academic_bp
from routes.class_routes import bp as class_bp
from routes.test_type_routes import test_type_bp
from routes.class_test_routes import class_test_bp
from routes.class_test_subject_routes import class_test_subject_bp
from routes.student_test_routes import student_test_bp
from routes.grade_scale_routes import grade_scale_bp
from routes.student_marks_routes import student_marks_bp
from routes.report_card_routes import report_bp as report_card_bp
from routes.test_attendance_routes import test_attendance_bp
from routes.config_routes import bp as config_bp
from routes.document_routes import document_routes


  


basedir = os.path.abspath(os.path.dirname(__file__))

FORBIDDEN_TEST_DB_NAMES = frozenset(
    {"erp", "mshifzedu", "prod", "production", "staging", "live", "main"}
)
FORBIDDEN_TEST_DB_USERS = frozenset({"root", "admin", "prod_user"})
FORBIDDEN_TEST_ENGINE_OPTION_KEYS = frozenset({"url", "creator", "async_creator"})
FORBIDDEN_TEST_CONNECT_ARG_KEYS = frozenset(
    {
        "database",
        "db",
        "host",
        "hostname",
        "port",
        "user",
        "username",
        "password",
        "passwd",
        "unix_socket",
        "read_default_file",
        "read_default_group",
        "init_command",
    }
)


def validate_test_engine_options(engine_options, *, label: str = "SQLALCHEMY_ENGINE_OPTIONS") -> None:
    """Reject destination-changing engine options while allowing harmless test overrides."""
    if engine_options is None:
        return
    if not isinstance(engine_options, dict):
        raise RuntimeError(f"{label} in test_config must be a dict.")

    for key in engine_options:
        if str(key).strip().lower() in FORBIDDEN_TEST_ENGINE_OPTION_KEYS:
            raise RuntimeError(
                f"Refusing destination-changing key {key!r} in {label} during test startup."
            )

    connect_args = engine_options.get("connect_args")
    if connect_args is not None:
        if not isinstance(connect_args, dict):
            raise RuntimeError(f"{label}['connect_args'] in test_config must be a dict.")
        for key in connect_args:
            if str(key).strip().lower() in FORBIDDEN_TEST_CONNECT_ARG_KEYS:
                raise RuntimeError(
                    f"Refusing destination-changing connect_args key {key!r} in {label} during test startup."
                )


def validate_test_config_isolation(test_config: dict, *, env_db_user: str | None = None) -> None:
    """Validate test_config DB URI, binds, and engine options before applying to app.config."""
    if test_config.get("TESTING") is not True:
        raise RuntimeError("test_config must explicitly set TESTING=True.")

    validate_disposable_test_db_url(
        test_config.get("SQLALCHEMY_DATABASE_URI"),
        env_db_user=env_db_user,
    )

    if "SQLALCHEMY_ENGINE_OPTIONS" in test_config:
        validate_test_engine_options(
            test_config.get("SQLALCHEMY_ENGINE_OPTIONS"),
            label="SQLALCHEMY_ENGINE_OPTIONS",
        )

    binds = test_config.get("SQLALCHEMY_BINDS")
    if binds is not None:
        if not isinstance(binds, dict):
            raise RuntimeError("SQLALCHEMY_BINDS in test_config must be a dict.")
        for bind_key, bind_val in binds.items():
            if isinstance(bind_val, str):
                validate_disposable_test_db_url(bind_val, env_db_user=env_db_user)
            elif isinstance(bind_val, dict):
                validate_disposable_test_db_url(bind_val.get("url"), env_db_user=env_db_user)
                validate_test_engine_options(
                    {k: v for k, v in bind_val.items() if k != "url"},
                    label=f"SQLALCHEMY_BINDS[{bind_key!r}]",
                )
            else:
                raise RuntimeError(
                    f"Invalid SQLALCHEMY_BINDS[{bind_key!r}] entry in test_config; expected URI string or dict."
                )


def validate_disposable_test_db_url(db_url: str, *, env_db_user: str | None = None) -> str:
    """Validate that a test SQLALCHEMY_DATABASE_URI points strictly to a disposable test DB."""
    if not db_url or not isinstance(db_url, str):
        raise RuntimeError("Test startup requires explicit SQLALCHEMY_DATABASE_URI in test_config.")

    try:
        parsed = make_url(db_url)
    except Exception as exc:
        raise RuntimeError(f"Invalid SQLALCHEMY_DATABASE_URI for test startup: {db_url!r}") from exc

    driver = (parsed.drivername or "").lower()
    allowed_drivers_raw = os.getenv("ALLOWED_TEST_DB_DRIVERS", "mysql+pymysql")
    allowed_drivers = {d.strip().lower() for d in allowed_drivers_raw.split(",") if d.strip()}
    if not any(driver.startswith(d) for d in allowed_drivers):
        raise RuntimeError(
            f"Disallowed test DB driver {driver!r}; expected one of {sorted(allowed_drivers)}."
        )

    host = (parsed.host or "").lower()
    allow_remote = os.getenv("ALLOW_ISOLATED_REMOTE_TEST_DB") == "1"
    whitelisted_hosts = {
        h.strip().lower()
        for h in os.getenv("ALLOWED_REMOTE_TEST_DB_HOSTS", "").split(",")
        if h.strip()
    }
    if host not in {"localhost", "127.0.0.1"} and not (allow_remote and host in whitelisted_hosts):
        raise RuntimeError(
            f"Refusing non-local test DB host {host!r} unless ALLOW_ISOLATED_REMOTE_TEST_DB=1 and whitelisted."
        )

    db_name = (parsed.database or "").strip()
    db_name_lower = db_name.lower()
    if not db_name or db_name_lower in FORBIDDEN_TEST_DB_NAMES:
        raise RuntimeError(f"Refusing forbidden database name {db_name!r} for testing.")
    if not (db_name_lower.startswith("test_") or db_name_lower.endswith("_test")):
        raise RuntimeError(
            f"Test database name {db_name!r} must start with 'test_' or end with '_test'."
        )

    username = (parsed.username or "").strip()
    if not username:
        raise RuntimeError("Test database URI must specify a dedicated non-privileged username.")
    forbidden_users = set(FORBIDDEN_TEST_DB_USERS)
    if env_db_user:
        forbidden_users.add(env_db_user.strip().lower())
    if username.lower() in forbidden_users:
        raise RuntimeError(f"Refusing privileged/default DB user {username!r} for test startup.")

    return db_name


def create_app(test_config=None):
    app = Flask(__name__, static_folder="../frontend/dist", static_url_path="/")

    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    if test_config is None:
        # -----------------------------
        # LOAD ENV (Production / CLI / Dev only; bypassed completely during tests)
        # -----------------------------
        load_dotenv(os.path.join(basedir, ".env"))
    else:
        validate_test_config_isolation(test_config, env_db_user=os.getenv("DB_USER"))

    # -----------------------------
    # CONFIG
    # -----------------------------
    env_name = "development" if test_config is not None else os.getenv("ENV", "development").lower()
    secret_key = (
        test_config.get("SECRET_KEY") if test_config is not None else None
    ) or os.getenv("SECRET_KEY")
    if env_name == "production":
        if not secret_key or len(secret_key) < 32:
            raise RuntimeError("SECRET_KEY must be configured with at least 32 characters in production.")
    elif not secret_key:
        secret_key = "dev-only-secret-key-change-before-production"
        if test_config is None:
            logging.getLogger(__name__).warning("SECRET_KEY not set. Using a development fallback key.")

    app.config["SECRET_KEY"] = secret_key
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

    if test_config is not None:
        app.config["SQLALCHEMY_DATABASE_URI"] = test_config["SQLALCHEMY_DATABASE_URI"]
    else:
        DB_USER = os.getenv("DB_USER")
        DB_PASSWORD = os.getenv("DB_PASSWORD")
        DB_HOST = os.getenv("DB_HOST")
        DB_PORT = os.getenv("DB_PORT")
        DB_NAME = os.getenv("DB_NAME")

        if DB_HOST:
            app.config["SQLALCHEMY_DATABASE_URI"] = (
                f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
            )
        else:
            app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///erp.db"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_POOL_SIZE"] = 20  
    app.config["SQLALCHEMY_MAX_OVERFLOW"] = 20  
    app.config["SQLALCHEMY_POOL_RECYCLE"] = 300  
    app.config["SQLALCHEMY_POOL_TIMEOUT"] = 30  
    app.config["SQLALCHEMY_POOL_PRE_PING"] = True 
    if test_config is not None:
        app.config.update(test_config)
    # -----------------------------
    # INIT EXTENSIONS
    # -----------------------------
    # Allow specific origins with credentials
   # CORS: strict allowlist in production via CORS_ALLOWED_ORIGINS (comma-separated)
    if env_name == "production":
        allowed_origins = [o.strip() for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()]
        if not allowed_origins:
            raise RuntimeError(
                "CORS_ALLOWED_ORIGINS environment variable is required in production "
                "and must contain at least one origin (comma-separated). "
                f"Current env_name={env_name!r}, allowed_origins={allowed_origins!r}. "
                "Set CORS_ALLOWED_ORIGINS (e.g. 'https://myapp.com') or change ENV to 'development'."
            )
    else:
        allowed_origins = [
            r"https://.*\.vercel\.app",
            "http://localhost:5173",
            "http://localhost:3000",
            r"http://192\.168\.[0-9]+\.[0-9]+:[0-9]+"
        ]
    CORS(app, resources={
        r"/*": {
            "origins": allowed_origins,
            "supports_credentials": True,
            "allow_headers": ["Content-Type", "Authorization", "X-Branch", "X-Location", "X-Academic-Year", "X-Requested-With"],
            "methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
        }
    })
    db.init_app(app)
    migrate.init_app(app, db)

    limiter.init_app(app)  
    cache.init_app(app, config={'CACHE_TYPE': 'SimpleCache', 'CACHE_DEFAULT_TIMEOUT': 300})


    # -----------------------------
    # REGISTER BLUEPRINTS
    # -----------------------------
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(fee_master_bp)
    app.register_blueprint(fee_transaction_bp)
    app.register_blueprint(attendance_bp)
    app.register_blueprint(report_bp)
    app.register_blueprint(org_bp)
    app.register_blueprint(academic_bp)
    app.register_blueprint(class_bp)
    app.register_blueprint(test_type_bp, url_prefix="/api/test-types")
    app.register_blueprint(class_test_bp, url_prefix="/api/class-tests")
    app.register_blueprint(class_test_subject_bp)
    app.register_blueprint(student_test_bp, url_prefix="/api")
    app.register_blueprint(grade_scale_bp)
    app.register_blueprint(student_marks_bp)
    app.register_blueprint(report_card_bp)
    app.register_blueprint(test_attendance_bp)
    app.register_blueprint(config_bp)
    app.register_blueprint(document_routes, url_prefix="/api/documents")


    from routes.hifz_routes import hifz_bp
    app.register_blueprint(hifz_bp, url_prefix="/api/hifz")

    from routes.petty_cash_routes import petty_cash_bp
    app.register_blueprint(petty_cash_bp, url_prefix="/api/petty-cash")

    from routes.petty_cash_report_routes import petty_cash_report_bp
    app.register_blueprint(petty_cash_report_bp, url_prefix="/api/petty-cash-report")

    from routes.remittance_routes import remittance_bp
    app.register_blueprint(remittance_bp, url_prefix="/api/remittances")

    # -----------------------------
    # SERVE UPLOADS (legacy - kept for backward compatibility)
    # -----------------------------
    @app.route('/uploads/<path:filename>')
    def serve_uploads(filename):
        return jsonify({"error": "Unauthorized"}), 403

    # -----------------------------
    # SERVE MEDIA (student photos + documents)
    # Stored at: HifzErpSoftwareApplication/Media/
    # URL:        /Media/student_document/<admission_no>/profile.jpg
    # -----------------------------
    media_folder = os.path.abspath(os.path.join(app.root_path, '..', 'Media'))

    @app.route('/Media/<path:filename>')
    def serve_media(filename):
        normalized = filename.replace("\\", "/")
        # Allow student profile photos to continue working, but prevent public access
        # to arbitrary student documents. Those must go through the authorized API.
        if normalized.startswith("student_document/"):
            basename = os.path.basename(normalized).lower()
            if basename not in {"profile.jpg", "profile.jpeg", "profile.png", "profile.webp"}:
                return jsonify({"error": "Unauthorized"}), 403
        return send_from_directory(media_folder, filename)

    # -----------------------------
    # FAVICON FIX
    # -----------------------------
    @app.route('/favicon.ico')
    def favicon():
        return '', 204

    # -----------------------------
    # SERVE FRONTEND (PRODUCTION)
    # -----------------------------
    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def serve(path):
        if path.startswith("api/"):
            return jsonify({"error": "Not Found"}), 404

        file_path = os.path.join(app.static_folder, path)
        if path and os.path.exists(file_path):
            return send_from_directory(app.static_folder, path)
        return send_from_directory(app.static_folder, "index.html")

    @app.errorhandler(413)
    def request_entity_too_large(error):
        return jsonify({'message': 'File too large. Maximum size is 16 MB.'}), 413

    return app


if __name__ == "__main__":
    app = create_app()

    # 🔴 RUN ONCE IF TABLES NOT CREATED (DEV ONLY)
    from extensions import db
    from flask_migrate import upgrade
    from sqlalchemy import inspect, text
    with app.app_context():
        try:
            upgrade()
            print("[SUCCESS] Database upgraded.")
        except Exception as mig_err:
            print(f"[ERROR] Migration failed: {mig_err}")
            import sys
            sys.exit(1)

    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
