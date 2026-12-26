import json
import logging
import threading
from datetime import time as clock
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02, b64urlencode
from pywebpush import WebPushException, webpush
from sqlalchemy import or_, update

from . import rules
from .models import ACTIVE, Device, User, db

log = logging.getLogger(__name__)
NUDGE_AT = clock(11, 0)

# The server posts to addresses that browsers hand it, so only accept the real
# push services. Otherwise a user could point it at an internal address.
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com")
PUSH_SUFFIXES = (".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")


def allowed_endpoint(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and port in (None, 443) and "@" not in parts.netloc
            and (host in PUSH_HOSTS or host.endswith(PUSH_SUFFIXES)))


def load_keys(app):
    """Read the notification keys, making them on first run."""
    path = Path(app.config["VAPID_KEY_FILE"])
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        new = Vapid02()
        new.generate_keys()
        new.save_key(str(path))
        path.chmod(0o600)
    vapid = Vapid02.from_file(str(path))
    app.extensions["vapid"] = vapid
    app.config["VAPID_PUBLIC_KEY"] = b64urlencode(vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def send(app, user, title, body) -> int:
    """Send to all of a user's devices. Returns how many accepted it."""
    sent = 0
    for device in list(user.devices):
        try:
            webpush(
                {"endpoint": device.endpoint,
                 "keys": {"p256dh": device.p256dh, "auth": device.auth}},
                json.dumps({"title": title, "body": body}),
                vapid_private_key=app.extensions["vapid"],
                vapid_claims={"sub": app.config["VAPID_CONTACT"]},
                ttl=3 * 3600, timeout=10,
            )
            sent += 1
        except WebPushException as err:
            if err.response is not None and err.response.status_code in (404, 410):
                db.session.delete(device)  # the browser unsubscribed
            else:
                log.warning("Reminder not delivered to device %s: %s", device.id, err)
        except Exception:
            log.exception("Reminder not delivered to device %s", device.id)
    db.session.commit()
    return sent


def _claim(user, column, day) -> bool:
    """Mark as sent first, so two server processes never both send."""
    done = db.session.execute(
        update(User).where(User.id == user.id, or_(column.is_(None), column != day))
        .values({column: day}).execution_options(synchronize_session=False))
    db.session.commit()
    return done.rowcount == 1


def send_due(app) -> int:
    from .web import local_now
    sent = 0
    users = db.session.scalars(
        db.select(User).where(User.id.in_(db.select(Device.user_id)))).all()
    for user in users:
        now = local_now(user)
        if rules.oath_kind(now) != rules.MORNING:
            continue
        today = rules.oath_day(now)
        left = [w for w in user.wishes if w.status == ACTIVE
                and not any(o.day == today for o in w.oaths)]
        if not left:
            continue
        time = now.time()
        if time >= NUDGE_AT:
            if _claim(user, User.last_nudge, today):
                sent += send(app, user, "Your morning is almost over",
                             "Type your goal before noon so today counts toward your %.")
        elif time >= clock.fromisoformat(user.remind_at):
            if _claim(user, User.last_reminder, today):
                sent += send(app, user, "Good morning! Time to type your goal",
                             "It will happen. You can do it.")
    return sent


def start_scheduler(app):
    def loop():
        while True:
            try:
                with app.app_context():
                    send_due(app)
            except Exception:
                log.exception("Reminder check failed")
            stop.wait(30)

    stop = threading.Event()
    threading.Thread(target=loop, daemon=True, name="reminders").start()
