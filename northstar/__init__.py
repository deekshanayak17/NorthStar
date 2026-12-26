import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import click
from flask import Flask
from flask_wtf import CSRFProtect
from sqlalchemy import event, inspect, text
from werkzeug.security import generate_password_hash

from . import reminders
from .models import User, db


def _secret_key(folder: Path) -> str:
    path = folder / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


def create_app(config=None):
    data = Path(os.environ.get("DATA_DIR", Path(__file__).parent.parent / "instance")).resolve()
    data.mkdir(parents=True, exist_ok=True)
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(data / 'northstar.db').as_posix()}",
        VAPID_KEY_FILE=str(data / "vapid_private.pem"),
        VAPID_CONTACT=os.environ.get("VAPID_CONTACT", "mailto:admin@example.com"),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=400),
        MAX_CONTENT_LENGTH=64 * 1024,
        WTF_CSRF_TIME_LIMIT=None,
        NOW=lambda: datetime.now(timezone.utc),
    )
    app.config.update(config or {})
    app.secret_key = (app.config.get("SECRET_KEY") or os.environ.get("SECRET_KEY")
                      or _secret_key(data))
    if os.environ.get("HTTPS") == "1":  # behind the host's HTTPS proxy
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app)

    db.init_app(app)
    CSRFProtect(app)
    reminders.load_keys(app)
    from .web import bp
    app.register_blueprint(bp)

    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _sqlite(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
        db.create_all()
        # Databases from earlier versions are missing these.
        for table, name, kind in (("wish", "target_date", "DATE"),
                                  ("wish", "description", "VARCHAR(2000)"),
                                  ("wish", "category", "VARCHAR(30)"),
                                  ("wish", "custom_category", "VARCHAR(40)"),
                                  ("oath", "text", "VARCHAR(2000)")):
            if name not in {c["name"] for c in inspect(db.engine).get_columns(table)}:
                db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"))
                db.session.commit()

    @app.cli.command("reset-password")
    @click.argument("email")
    @click.password_option()
    def reset_password(email, password):
        """Set a new password for someone who forgot theirs."""
        user = db.session.scalar(db.select(User).filter_by(email=email.lower()))
        if not user:
            raise click.ClickException("No such user")
        user.password_hash = generate_password_hash(password)
        db.session.commit()
        click.echo("Password changed.")

    return app
