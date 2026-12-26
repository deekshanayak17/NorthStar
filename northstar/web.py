import re
import time
from collections import defaultdict, deque
from calendar import Calendar
from datetime import date, timedelta
from functools import wraps
from zoneinfo import ZoneInfo, available_timezones

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, send_from_directory, session, url_for)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from . import reminders, rules, typing_check
from .models import ACTIVE, CAME_TRUE, LET_GO, WAITING, Device, Oath, User, Wish, db

bp = Blueprint("web", __name__)
MAX_ACTIVE = 3
MAX_WISHES = 100
MAX_DEVICES = 10
MAX_YEARS = 10
CATEGORIES = ("Career", "Fitness", "Health", "Finance", "Relationships",
              "Personal Growth", "Education", "Lifestyle", "Other")
MAX_CUSTOM_CATEGORY = 40
MAX_DESCRIPTION = 500  # it is typed by hand every day
MARKS = {"morning": "typed in the morning", "late": "typed late", "missed": "missed",
         "open": "not typed yet", "free": "not counted", "outside": "before this goal"}
ZONES = sorted(z for z in available_timezones() if "/" in z or z == "UTC")
REMIND_TIMES = [f"{h:02}:{m:02}" for h in range(4, 11) for m in (0, 30)][:-1]

_failures = defaultdict(deque)  # failed logins by username and address
_DUMMY_HASH = generate_password_hash("not a real password")


# ---------- helpers ----------

def local_now(user):
    return current_app.config["NOW"]().astimezone(ZoneInfo(user.timezone))


def wish_state(wish, today):
    end = wish.ended_on or today
    return rules.replay(wish.started_on, end, {o.day: o.kind for o in wish.oaths},
                        wish.target_date)


@bp.app_template_filter("pct")
def pct(value):
    return f"{round(value, 1 if value >= 1 else 2):g}"


def message(s):
    """The line of encouragement for a wish, as (headline, detail)."""
    left = rules.STREAK_LENGTH - s.streak_step
    mornings = f"{left} more morning{'s' if left > 1 else ''}"
    if s.to_win_back:
        return ("Your comeback is on." if s.done_today else "Start your comeback.",
                f"{mornings} in a row {'win' if left > 1 else 'wins'} back "
                f"{pct(s.to_win_back)}%, plus {pct(s.next_gain)}% more.")
    if s.percent == 100:
        return "You made it to 100%.", "Keep typing it until it comes true."
    if s.done_today:
        return ("You're on it. It will happen!",
                f"{mornings} and your success rises {pct(s.next_gain)}%.")
    if s.missed % rules.MISS_LIMIT == rules.MISS_LIMIT - 1:
        return "Don't let it slip today.", f"Miss today and your success drops {pct(s.next_loss)}%."
    if s.missed:
        return "Your streak broke, your goal didn't.", "Type your goal today to start again."
    return "You can do it.", f"{mornings} and your success rises {pct(s.next_gain)}%."


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.is_json:
                abort(401)
            return redirect(url_for("web.login"))
        return view(*args, **kwargs)
    return wrapped


def own_wish(wish_id):
    wish = db.session.get(Wish, wish_id)
    if wish is None or wish.user_id != g.user.id:
        abort(404)
    return wish


def active_count():
    return sum(w.status == ACTIVE for w in g.user.wishes)


def sign_in(user):
    session.clear()
    session.permanent = True
    session["user_id"] = user.id


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="oath-page")


@bp.before_app_request
def load_user():
    g.user = db.session.get(User, session["user_id"]) if "user_id" in session else None


@bp.after_app_request
def headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------- accounts ----------

@bp.get("/welcome")
def welcome():
    return redirect(url_for("web.today")) if g.user else render_template("welcome.html")


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if g.user:
        return redirect(url_for("web.today"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        zone = request.form.get("timezone", "")
        if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Enter a full email address, like name@example.com.", "error")
        elif not 8 <= len(password) <= 200:
            flash("Use a password with at least 8 characters.", "error")
        else:
            user = User(email=email, password_hash=generate_password_hash(password),
                        timezone=zone if zone in available_timezones() else "UTC")
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("That email already has an account. Log in instead.", "error")
            else:
                sign_in(user)
                return redirect(url_for("web.today"))
    return render_template("account.html", mode="signup"), 400 if request.method == "POST" else 200


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("web.today"))
    status = 200
    if request.method == "POST":
        name = request.form.get("email", "").strip().lower()[:254]
        tries = _failures[(name, request.remote_addr)]
        while tries and tries[0] < time.monotonic() - 900:
            tries.popleft()
        user = db.session.scalar(db.select(User).filter_by(email=name))
        if len(tries) >= 10:
            flash("Too many tries. Wait 15 minutes, then try again.", "error")
            status = 429
        elif check_password_hash(user.password_hash if user else _DUMMY_HASH,
                                 request.form.get("password", "")[:200]) and user:
            _failures.pop((name, request.remote_addr), None)
            sign_in(user)
            return redirect(url_for("web.today"))
        else:
            tries.append(time.monotonic())
            flash("That email and password don't match.", "error")
            status = 401
    return render_template("account.html", mode="login"), status


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.welcome"))


# ---------- home ----------

@bp.get("/")
def today():
    if g.user is None:
        return redirect(url_for("web.welcome"))
    now = local_now(g.user)
    day = rules.oath_day(now)
    week = [day - timedelta(days=n) for n in range(6, -1, -1)]
    cards = [(w, s, message(s), [(d, day_mark(w, d, day)) for d in week]) for w in g.user.wishes if w.status == ACTIVE
             for s in [wish_state(w, day)]]
    return render_template("today.html", cards=cards, day=day, marks=MARKS,
                           morning=rules.oath_kind(now) == rules.MORNING,
                           has_device=bool(g.user.devices))


# ---------- a goal and its calendar ----------

def read_description():
    return request.form.get("description", "").replace("\r\n", "\n").strip()


def good_description(description):
    return 3 <= len(description) <= MAX_DESCRIPTION


def parse_day(value):
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None


def good_target(target, today):
    return target is not None and (
        rules.MIN_DAYS_TO_TARGET <= (target - today).days <= 366 * MAX_YEARS)


def day_mark(wish, day, today):
    """What a calendar day shows for a goal."""
    if day > today:
        return "future"
    if day < wish.started_on or (wish.ended_on and day > wish.ended_on):
        return "outside"
    kind = next((o.kind for o in wish.oaths if o.day == day), None)
    if kind:
        return kind
    if day == today and wish.status == ACTIVE:
        return "open"
    # The same days that rules.replay does not count as missed.
    return "free" if day in (wish.started_on, wish.ended_on) else "missed"


@bp.route("/goals/new", methods=["GET", "POST"])
@login_required
def new_goal():
    day = rules.oath_day(local_now(g.user))
    status = 200
    if request.method == "POST":
        status = 400
        category = request.form.get("category")
        custom = " ".join(request.form.get("custom_category", "").split())
        title = " ".join(request.form.get("title", "").split())
        target = parse_day(request.form.get("target"))
        if category not in CATEGORIES:
            flash("Choose a category.", "error")
        elif category == "Other" and not 1 <= len(custom) <= MAX_CUSTOM_CATEGORY:
            flash(f"Enter your category in up to {MAX_CUSTOM_CATEGORY} characters.", "error")
        elif not 3 <= len(title) <= 140:
            flash("Write a goal title of 3 to 140 characters.", "error")
        elif not good_description(read_description()):
            flash(f"Write a description of 3 to {MAX_DESCRIPTION} characters.", "error")
        elif not good_target(target, day):
            flash(f"Pick a target date at least {rules.MIN_DAYS_TO_TARGET} days from today.", "error")
        elif len(g.user.wishes) >= MAX_WISHES:
            flash("Your list is full. Delete an old goal to add another.", "error")
        else:
            wish = Wish(user=g.user, text=title, description=read_description(), category=category,
                        custom_category=custom if category == "Other" else None,
                        year=target.year, target_date=target)
            if active_count() < MAX_ACTIVE:
                wish.status, wish.started_on = ACTIVE, day
            db.session.add(wish)
            db.session.commit()
            if wish.status == WAITING:
                flash(f"Saved for later. You already have {MAX_ACTIVE} active goals.", "good")
                return redirect(url_for("web.goals"))
            flash("Your goal is saved. Open its calendar to write it for today.", "good")
            return redirect(url_for("web.today"))
    return render_template("new_goal.html", categories=CATEGORIES,
                           max_custom=MAX_CUSTOM_CATEGORY, max_description=MAX_DESCRIPTION,
                           earliest=day + timedelta(days=rules.MIN_DAYS_TO_TARGET)), status


@bp.get("/goals/<int:wish_id>")
@login_required
def goal(wish_id):
    """A goal's calendar. Each date opens on its own page."""
    wish = own_wish(wish_id)
    if wish.started_on is None:
        return redirect(url_for("web.goals"))
    today = rules.oath_day(local_now(g.user))
    last = min(today, wish.ended_on or today)
    first_month = wish.started_on.replace(day=1)
    last_month = max(last, wish.target_date or last).replace(day=1)
    month = parse_day(f"{request.args.get('month', '')}-01") or last
    month = max(first_month, min(month.replace(day=1), last_month))
    weeks = Calendar(firstweekday=0).monthdatescalendar(month.year, month.month)
    before = (month - timedelta(days=1)).replace(day=1)
    after = (month + timedelta(days=32)).replace(day=1)
    return render_template(
        "goal.html", wish=wish, today=today, weeks=weeks, month=month,
        marks={d: day_mark(wish, d, today) for week in weeks for d in week if d.month == month.month},
        before=before if before >= first_month else None,
        after=after if after <= last_month else None,
        days_left=(wish.target_date - today).days if wish.target_date else None,
        max_description=MAX_DESCRIPTION, earliest=today + timedelta(days=rules.MIN_DAYS_TO_TARGET))


@bp.route("/goals/<int:wish_id>/day/<day>", methods=["GET", "POST"])
@login_required
def goal_day(wish_id, day):
    """One date of a goal: a box to type in today, view-only for past days."""
    wish = own_wish(wish_id)
    chosen = parse_day(day)
    if chosen is None:
        abort(404)
    if wish.started_on is None:
        return redirect(url_for("web.goals"))
    now = local_now(g.user)
    today, kind = rules.oath_day(now), rules.oath_kind(now)
    mark = day_mark(wish, chosen, today)
    if mark in ("future", "outside"):
        flash("That date hasn't come yet." if mark == "future"
              else "This goal wasn't active on that date.", "error")
        return redirect(url_for("web.goal", wish_id=wish.id))

    error = None
    if request.method == "POST":
        if mark != "open":
            flash("Only today can be written. Past days can't be changed.", "error")
            return redirect(url_for("web.goal_day", wish_id=wish.id, day=chosen))
        try:
            opened, opened_at = signer().loads(request.form.get("opened", ""),
                                               max_age=86400, return_timestamp=True)
            seconds = time.time() - opened_at.timestamp()
            inputs = int(request.form.get("inputs", 0))
        except (BadSignature, ValueError):
            opened, seconds, inputs = None, 0, 0
        if opened != [wish.id, today.isoformat()]:
            error = "This page was open too long. Type your goal once more."
        else:
            # Timestamps are whole seconds, so allow for rounding.
            error = typing_check.problem(wish.phrase, request.form.get("typed", "")[:4000],
                                         seconds + 1, inputs)
        if error is None:
            db.session.add(Oath(wish=wish, day=today, kind=kind, text=wish.phrase))
            try:
                db.session.commit()
            except IntegrityError:  # sent twice
                db.session.rollback()
            return redirect(url_for("web.kept", wish_id=wish.id))
    return render_template(
        "day.html", wish=wish, chosen=chosen, today=today, mark=mark, error=error,
        morning=kind == rules.MORNING,
        typed=next((o.text or wish.text for o in wish.oaths if o.day == chosen), None),
        opened=signer().dumps([wish.id, today.isoformat()])), 400 if error else 200


@bp.post("/goals/<int:wish_id>/details")
@login_required
def change_details(wish_id):
    """Change the date and, where the form has it, the description. Days already
    typed keep the words that were typed then."""
    wish = own_wish(wish_id)
    target = parse_day(request.form.get("target"))
    if wish.status not in (ACTIVE, WAITING):
        abort(400)
    if target != wish.target_date and not good_target(target, rules.oath_day(local_now(g.user))):
        flash(f"Pick a target date at least {rules.MIN_DAYS_TO_TARGET} days from today.", "error")
    elif "description" in request.form and not good_description(read_description()):
        flash(f"Write a description of 3 to {MAX_DESCRIPTION} characters.", "error")
    else:
        moved = target != wish.target_date
        if target:
            wish.target_date, wish.year = target, target.year
        if "description" in request.form:
            wish.description = read_description()
        db.session.commit()
        flash("Saved. Your success % now fits the new date." if moved else "Saved.", "good")
    return redirect(url_for("web.goal", wish_id=wish.id))


@bp.get("/goals/<int:wish_id>/kept")
@login_required
def kept(wish_id):
    wish = own_wish(wish_id)
    day = rules.oath_day(local_now(g.user))
    if wish.status != ACTIVE:
        return redirect(url_for("web.today"))
    after = wish_state(wish, day)
    if not after.done_today:
        return redirect(url_for("web.goal_day", wish_id=wish.id, day=day))
    before = rules.replay(wish.started_on, day,
                          {o.day: o.kind for o in wish.oaths if o.day != day}, wish.target_date)
    following = next((w for w in g.user.wishes if w.status == ACTIVE
                      and not wish_state(w, day).done_today), None)
    return render_template("kept.html", wish=wish, state=after, before=before,
                           rise=after.percent - before.percent, message=message(after),
                           following=following, today=day)


# ---------- the goal list ----------

@bp.get("/goals")
@login_required
def goals():
    day = rules.oath_day(local_now(g.user))
    order = {ACTIVE: 0, WAITING: 1}
    return render_template(
        "goals.html", wishes=sorted(g.user.wishes, key=lambda w: (order.get(w.status, 2), w.id)),
        states={w.id: wish_state(w, day) for w in g.user.wishes if w.started_on},
        free=MAX_ACTIVE - active_count(), max_active=MAX_ACTIVE)


@bp.post("/goals/<int:wish_id>/<action>")
@login_required
def change_goal(wish_id, action):
    wish = own_wish(wish_id)
    day = rules.oath_day(local_now(g.user))
    if action == "start" and wish.status == WAITING:
        if active_count() >= MAX_ACTIVE:
            flash(f"You can keep {MAX_ACTIVE} goals active. Finish or let go of one first.", "error")
        else:
            wish.status, wish.started_on = ACTIVE, day
    elif action == "came-true" and wish.status == ACTIVE:
        wish.status, wish.ended_on = CAME_TRUE, day
        flash("Your goal came true. You did this!", "good")
    elif action == "let-go" and wish.status == ACTIVE:
        wish.status, wish.ended_on = LET_GO, day
    elif action == "delete" and wish.status != ACTIVE:
        db.session.delete(wish)
    else:
        abort(400)
    db.session.commit()
    return redirect(url_for("web.goals"))


# ---------- settings and reminders ----------

@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        zone, remind_at = request.form.get("timezone"), request.form.get("remind_at")
        if zone in available_timezones() and remind_at in REMIND_TIMES:
            g.user.timezone, g.user.remind_at = zone, remind_at
            db.session.commit()
            flash("Saved.", "good")
        else:
            flash("Pick a time and a time zone from the lists.", "error")
        return redirect(url_for("web.settings"))
    zones = ZONES if g.user.timezone in ZONES else [g.user.timezone, *ZONES]
    return render_template("settings.html", zones=zones, times=REMIND_TIMES)


@bp.post("/settings/delete-account")
@login_required
def delete_account():
    if not check_password_hash(g.user.password_hash, request.form.get("password", "")[:200]):
        flash("That password isn't right, so nothing was deleted.", "error")
        return redirect(url_for("web.settings"))
    db.session.delete(g.user)
    db.session.commit()
    session.clear()
    return redirect(url_for("web.welcome"))


@bp.get("/push/key")
@login_required
def push_key():
    return jsonify(key=current_app.config["VAPID_PUBLIC_KEY"])


@bp.post("/push/subscribe")
@login_required
def push_subscribe():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
    endpoint, p256dh, auth = data.get("endpoint"), keys.get("p256dh"), keys.get("auth")
    if not all(isinstance(v, str) for v in (endpoint, p256dh, auth)) or not (
            len(endpoint) <= 1000 and len(p256dh) <= 200 and len(auth) <= 100
            and reminders.allowed_endpoint(endpoint)):
        return jsonify(error="This browser's notification service isn't supported."), 400
    device = db.session.scalar(db.select(Device).filter_by(endpoint=endpoint))
    if device is None:
        if len(g.user.devices) >= MAX_DEVICES:
            db.session.delete(min(g.user.devices, key=lambda d: d.id))
        device = Device(endpoint=endpoint)
        db.session.add(device)
    device.user_id, device.p256dh, device.auth = g.user.id, p256dh, auth
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/push/unsubscribe")
@login_required
def push_unsubscribe():
    data = request.get_json(silent=True) or {}
    endpoint = data.get("endpoint") if isinstance(data, dict) else None
    for device in list(g.user.devices):
        if device.endpoint == endpoint:
            db.session.delete(device)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/push/test")
@login_required
def push_test():
    sent = reminders.send(current_app._get_current_object(), g.user, "Reminders are on",
                          "This is how your morning reminder will look.")
    return jsonify(sent=sent)


@bp.get("/sw.js")
def service_worker():
    response = send_from_directory(current_app.static_folder, "sw.js",
                                   mimetype="text/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


@bp.app_template_filter("nice_time")
def nice_time(value):
    hour, minute = map(int, value.split(":"))
    return f"{hour % 12 or 12}:{minute:02} {'AM' if hour < 12 else 'PM'}"


@bp.app_template_filter("nice_day")
def nice_day(value: date):
    return f"{value:%A}, {value.day} {value:%B}"


@bp.app_template_filter("full_date")
def full_date(value: date):
    return f"{value.day} {value:%B %Y}"
