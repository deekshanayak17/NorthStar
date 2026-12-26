from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

WAITING, ACTIVE, CAME_TRUE, LET_GO = "waiting", "active", "came_true", "let_go"


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    # Lowercase. The column was called username before sign-up asked for an email,
    # and accounts from then still log in with their username.
    email = db.Column("username", db.String(254), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    timezone = db.Column(db.String(64), nullable=False, default="UTC")
    remind_at = db.Column(db.String(5), nullable=False, default="07:00")
    last_reminder = db.Column(db.Date)
    last_nudge = db.Column(db.Date)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    wishes = db.relationship("Wish", backref="user", cascade="all, delete-orphan",
                             order_by="Wish.id")
    notes = db.relationship("Note", cascade="all, delete-orphan")
    devices = db.relationship("Device", backref="user", cascade="all, delete-orphan")


class Wish(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False, index=True)
    text = db.Column(db.String(140), nullable=False)  # the goal title
    category = db.Column(db.String(30))  # empty for goals from before categories
    custom_category = db.Column(db.String(40))  # only when category is "Other"
    description = db.Column(db.String(2000))
    year = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(10), nullable=False, default=WAITING)
    started_on = db.Column(db.Date)
    ended_on = db.Column(db.Date)
    target_date = db.Column(db.Date)  # empty for wishes made before goals had one
    oaths = db.relationship("Oath", backref="wish", cascade="all, delete-orphan")

    @property
    def category_name(self):
        return self.custom_category or self.category

    @property
    def phrase(self):
        """What gets typed every day. Goals from before descriptions use the title."""
        return self.description or self.text


class Oath(db.Model):
    __table_args__ = (db.UniqueConstraint("wish_id", "day"),)
    id = db.Column(db.Integer, primary_key=True)
    wish_id = db.Column(db.ForeignKey("wish.id"), nullable=False)
    day = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(10), nullable=False)
    # What was typed. Empty for days from when the title was typed.
    text = db.Column(db.String(2000))
    typed_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Note(db.Model):
    """Day notes from an earlier version. No longer shown, kept so nothing is lost."""
    __table_args__ = (db.UniqueConstraint("user_id", "day"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    day = db.Column(db.Date, nullable=False)
    text = db.Column(db.String(1000), nullable=False)


class Device(db.Model):
    """A browser that agreed to receive reminders."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False, index=True)
    endpoint = db.Column(db.String(1000), unique=True, nullable=False)
    p256dh = db.Column(db.String(200), nullable=False)
    auth = db.Column(db.String(100), nullable=False)
