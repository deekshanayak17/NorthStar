import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pywebpush import WebPushException

from northstar import create_app, reminders, web
from northstar.models import Device, User, Wish, db

WISH = "I will run a marathon"
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"


@pytest.fixture
def env(tmp_path, monkeypatch):
    clock = SimpleNamespace(now=datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc))  # 7 AM IST
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/t.db", "SECRET_KEY": "t",
        "VAPID_KEY_FILE": str(tmp_path / "k.pem"), "WTF_CSRF_ENABLED": False,
        "NOW": lambda: clock.now})
    web._failures.clear()
    opened = web.time.time()
    monkeypatch.setattr(web, "time", SimpleNamespace(
        time=lambda: opened + 60, monotonic=web.time.monotonic))
    return SimpleNamespace(app=app, clock=clock, client=app.test_client())


def signup(client, name="asha@example.com"):
    return client.post("/signup", data={"email": name, "password": "sunrise123",
                                        "timezone": "Asia/Kolkata"})


def add(client, description=WISH, target="2027-12-31", title="Marathon", category="Fitness", **more):
    return client.post("/goals/new", data={"category": category, "title": title, "target": target,
                                           "description": description, **more}, follow_redirects=True)


def type_goal(client, wish_id=1, typed=WISH, inputs=21, opened=None, day=None):
    url = day and f"/goals/{wish_id}/day/{day}" or today_link(client, wish_id)
    if opened is None:
        found = re.search(r'name="opened" value="([^"]+)"', client.get(url).text)
        opened = found[1] if found else ""
    return client.post(url, data={"typed": typed, "inputs": inputs, "opened": opened})


def today_link(client, wish_id=1):
    """The date marked as today in the goal's calendar."""
    return re.search(r'href="([^"]+)"[^>]*aria-current="date"', client.get(f"/goals/{wish_id}").text)[1]


def test_three_mornings_raise_the_percent(env):
    signup(env.client); add(env.client)
    for _ in range(3):
        assert type_goal(env.client).location == "/goals/1/kept"
        env.clock.now += timedelta(days=1)
    env.clock.now -= timedelta(days=1)
    assert "+0.37%" in env.client.get("/goals/1/kept").text
    assert "10.4%" in env.client.get("/").text


def test_one_oath_a_day(env):
    signup(env.client); add(env.client)
    type_goal(env.client)
    assert type_goal(env.client).location == "/goals/1/day/2027-01-01"
    with env.app.app_context():
        assert len(db.session.get(Wish, 1).oaths) == 1


def test_wrong_pasted_and_unsigned_oaths_are_refused(env):
    signup(env.client); add(env.client)
    assert type_goal(env.client, typed="something else").status_code == 400
    assert type_goal(env.client, inputs=1).status_code == 400
    assert env.client.post("/goals/1/day/2027-01-01", data={"typed": WISH, "inputs": 21}).status_code == 400
    assert env.client.post("/goals/1/day/2027-01-01", data={"typed": WISH, "inputs": "x"}).status_code == 400


def test_only_three_active(env):
    signup(env.client)
    for n in range(4):
        add(env.client, f"Goal number {n}")
    env.client.post("/goals/4/start")
    with env.app.app_context():
        assert [w.status for w in db.session.scalars(db.select(Wish))] == ["active"] * 3 + ["waiting"]
    env.client.post("/goals/1/came-true")
    env.client.post("/goals/4/start")
    with env.app.app_context():
        assert db.session.get(Wish, 4).status == "active"


def test_other_peoples_wishes_are_hidden(env):
    signup(env.client); add(env.client)
    other = env.app.test_client()
    signup(other, "ben@example.com")
    assert other.get("/goals/1").status_code == 404
    assert other.post("/goals/1/let-go").status_code == 404


def test_login(env):
    signup(env.client)
    other = env.app.test_client()
    assert other.get("/goals").location == "/login"
    assert signup(other).status_code == 400  # name taken
    good = {"email": "Asha@Example.com", "password": "sunrise123"}
    assert other.post("/login", data=good).location == "/"
    third = env.app.test_client()
    for _ in range(10):
        assert third.post("/login", data={"email": "asha@example.com", "password": "no"}).status_code == 401
    assert third.post("/login", data=good).status_code == 429


def test_wish_text_is_escaped(env):
    signup(env.client)
    bad = "<script>alert(1)</script>"
    home = add(env.client, bad, title=bad, category="Other", custom_category=bad).text
    for page in (home, env.client.get("/goals").text, env.client.get("/goals/1").text,
                 env.client.get(today_link(env.client)).text):
        assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_delete_account_removes_everything(env):
    signup(env.client); add(env.client); type_goal(env.client)
    env.client.post("/settings/delete-account", data={"password": "wrong"})
    with env.app.app_context():
        assert db.session.get(User, 1)
    env.client.post("/settings/delete-account", data={"password": "sunrise123"})
    with env.app.app_context():
        assert not db.session.get(User, 1) and not db.session.get(Wish, 1)


def subscribe(client, endpoint=ENDPOINT):
    return client.post("/push/subscribe", json={"endpoint": endpoint,
                                                "keys": {"p256dh": "k", "auth": "a"}})


@pytest.mark.parametrize("url", [
    "http://fcm.googleapis.com/x", "https://localhost/x", "https://169.254.169.254/x",
    "https://evilfcm.googleapis.com.evil.com/x", "https://fcm.googleapis.com@evil.com/x",
    "https://fcm.googleapis.com:8443/x"])
def test_only_real_push_services(env, url):
    signup(env.client)
    assert subscribe(env.client, url).status_code == 400


def test_reminder_then_nudge_once_each_and_only_if_needed(env, monkeypatch):
    calls = []
    monkeypatch.setattr(reminders, "webpush", lambda *a, **k: calls.append(a[1]))
    signup(env.client); add(env.client)
    assert subscribe(env.client).status_code == 200

    def at(day, hour, minute=0):  # India time
        env.clock.now = datetime(2027, 1, day, hour, minute, tzinfo=timezone(timedelta(hours=5.5)))
        with env.app.app_context():
            return reminders.send_due(env.app)

    assert [at(2, 6, 59), at(2, 7), at(2, 7, 1), at(2, 11), at(2, 11, 1), at(2, 12)] == [0, 1, 0, 1, 0, 0]
    assert at(3, 7) == 1
    type_goal(env.client)
    assert at(3, 11) == 0
    assert "Good morning" in calls[0] and "almost over" in calls[1]
    assert not any(WISH in c for c in calls)  # wishes stay off the lock screen


def test_dead_devices_are_forgotten(env, monkeypatch):
    def gone(*a, **k):
        raise WebPushException("gone", response=SimpleNamespace(status_code=410))
    monkeypatch.setattr(reminders, "webpush", gone)
    signup(env.client); subscribe(env.client)
    assert env.client.post("/push/test").json == {"sent": 0}
    with env.app.app_context():
        assert db.session.scalar(db.select(Device)) is None


def test_flow_from_sign_up_to_the_goal_calendar(env):
    assert signup(env.client, "not-an-email").status_code == 400
    assert signup(env.client).location == "/"
    assert "Set a goal" in env.client.get("/").text
    for bad in ("", "2027-01-01", "2027-01-03", "2026-05-01", "2099-01-01", "soon"):  # today is 1 January 2027
        assert add(env.client, target=bad).status_code == 400
    for bad in ("", "x" * 501):
        assert add(env.client, description=bad).status_code == 400
    home = add(env.client, target="2027-02-10", description="Slow and steady.\n<b>5 km</b> first").text
    assert "Your goal is saved" in home and "Open calendar" in home and 'href="/goals/1"' in home
    page = env.client.get("/goals/1").text
    assert 'id="typed"' not in page and "Slow and steady" in page  # only in the edit form
    day = env.client.get(today_link(env.client)).text
    assert 'id="typed"' in day and "Slow and steady.\n&lt;b&gt;5 km" in day and "Marathon" in day
    # The title is not enough, and a line break can be typed as a space.
    assert type_goal(env.client, typed="Marathon").status_code == 400
    assert type_goal(env.client, typed="slow and steady. <b>5 km</b> first").status_code == 302
    assert "Target 10 February 2027, 40 days to go" in page and "January 2027" in page


def test_categories_are_checked_and_saved_with_each_goal(env):
    signup(env.client)
    for wrong in ({"category": ""}, {"category": "Cooking"}, {"category": "Other"},
                  {"category": "Other", "custom_category": "  "},
                  {"category": "Other", "custom_category": "x" * 41}, {"title": ""}):
        assert add(env.client, **wrong).status_code == 400
    page = add(env.client, target="", category="Other", custom_category="Travel", title="See Japan").text
    for kept in ('value="Travel" required', 'value="See Japan"', WISH, "<option selected>Other"):
        assert kept in page                                     # nothing to fill in twice
    add(env.client, title="Run 5 km")
    add(env.client, title="Run 10 km", custom_category="ignored")   # same category again
    add(env.client, title="See Japan", category="Other", custom_category=" Travel ")
    with env.app.app_context():
        saved = [(w.category, w.custom_category, w.text, w.description, str(w.target_date))
                 for w in db.session.scalars(db.select(Wish))]
    assert saved == [("Fitness", None, "Run 5 km", WISH, "2027-12-31"),
                     ("Fitness", None, "Run 10 km", WISH, "2027-12-31"),
                     ("Other", "Travel", "See Japan", WISH, "2027-12-31")]
    assert "Travel" in env.client.get("/goals").text


def test_future_days_cannot_be_opened_or_filled(env):
    signup(env.client); add(env.client, target="2027-02-10")
    page = env.client.get("/goals/1?month=2027-02").text
    assert "February 2027" in page and "/goals/1/day/2027-02" not in page
    for day in ("2027-01-02", "2027-02-05", "2026-12-31", "9999-12-31"):
        assert env.client.get(f"/goals/1/day/{day}").location == "/goals/1"
    stale = re.search(r'name="opened" value="([^"]+)"', env.client.get("/goals/1/day/2027-01-01").text)[1]
    assert type_goal(env.client, day="2027-01-02", opened=stale).location == "/goals/1"
    env.clock.now += timedelta(days=1)
    assert type_goal(env.client, opened=stale).status_code == 400  # opened yesterday
    assert env.client.get("/goals/1/day/nonsense").status_code == 404
    with env.app.app_context():
        assert db.session.get(Wish, 1).oaths == []


def test_past_days_can_be_viewed_but_not_changed(env):
    signup(env.client); add(env.client)
    type_goal(env.client)                   # 1 January
    env.clock.now += timedelta(days=2)      # the 2nd is missed
    first = env.client.get("/goals/1/day/2027-01-01").text
    assert "Typed in the morning" in first and WISH in first and 'id="typed"' not in first
    missed = env.client.get("/goals/1/day/2027-01-02").text
    assert "Saturday, 2 January" in missed and "Missed" in missed and 'id="typed"' not in missed
    fresh = re.search(r'name="opened" value="([^"]+)"', env.client.get("/goals/1/day/2027-01-03").text)[1]
    assert type_goal(env.client, day="2027-01-02", opened=fresh).location == "/goals/1/day/2027-01-02"
    with env.app.app_context():
        assert len(db.session.get(Wish, 1).oaths) == 1
    for month in ("0000-99", "9999-12", "0001-01", "x"):
        assert env.client.get(f"/goals/1?month={month}").status_code == 200


def test_target_date_can_move_and_passes_gently(env):
    signup(env.client); add(env.client, target="2027-01-04")
    env.client.post("/goals/1/details", data={"target": "2026-01-01"})
    assert "4 January 2027" in env.client.get("/goals/1").text
    env.clock.now += timedelta(days=5)
    assert "Did it happen?" in env.client.get("/goals/1").text
    env.client.post("/goals/1/details", data={"target": "2027-03-01"})
    assert "Target 1 March 2027" in env.client.get("/goals/1").text


def test_changing_the_description_keeps_what_was_typed_before(env):
    signup(env.client); add(env.client); type_goal(env.client)
    env.client.post("/goals/1/details", data={"description": "I will swim", "target": "2027-12-31"})
    env.clock.now += timedelta(days=1)
    past = env.client.get("/goals/1/day/2027-01-01").text
    assert WISH in past and "I will swim" not in past
    assert type_goal(env.client).status_code == 400
    assert type_goal(env.client, typed="I will swim").status_code == 302


def test_description_can_be_edited_close_to_the_target(env):
    signup(env.client); add(env.client, target="2027-01-04", description="old words")
    env.clock.now += timedelta(days=2)
    def save(**data):
        return env.client.post("/goals/1/details", data=data, follow_redirects=True).text
    page = save(description="new words", target="2027-01-04")
    assert "new words" in page and "old words" not in page
    assert "new words" in save(target="2027-05-01")          # the short form leaves it alone
    assert "at least 3 days" in save(description="lost", target="2027-01-05")


def test_a_database_from_the_first_version_keeps_working(tmp_path):
    """Accounts with usernames, and wishes without a target date."""
    import sqlite3
    from werkzeug.security import generate_password_hash
    old = sqlite3.connect(tmp_path / "old.db")
    old.executescript(OLD_SCHEMA)
    old.execute("INSERT INTO user VALUES (1, 'asha', ?, 'Asia/Kolkata', '07:00', NULL, NULL, '2026-12-25 00:00:00')",
                (generate_password_hash("sunrise123"),))
    old.execute("INSERT INTO wish VALUES (1, 1, ?, 2027, 'active', '2026-12-25', NULL)", (WISH,))
    old.execute("INSERT INTO oath VALUES (1, 1, '2026-12-25', 'morning', '2026-12-25 03:00:00')")
    old.commit(); old.close()
    config = {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/old.db", "SECRET_KEY": "t",
              "VAPID_KEY_FILE": str(tmp_path / "k.pem"), "WTF_CSRF_ENABLED": False,
              "NOW": lambda: datetime(2026, 12, 26, 3, tzinfo=timezone.utc)}
    create_app(config)
    client = create_app(config).test_client()  # starting twice must be fine too
    assert client.post("/login", data={"email": "asha", "password": "sunrise123"}).location == "/"
    page = client.get("/goals/1").text
    assert WISH in page and "When do you want to reach this goal?" in page
    client.post("/goals/1/details", data={"target": "2027-06-01"})
    assert "Target 1 June 2027" in client.get("/goals/1").text
    # Without a description the title is still what gets typed, then and now.
    assert WISH in client.get("/goals/1/day/2026-12-25").text
    assert f'data-wish="{WISH}"' in client.get("/goals/1/day/2026-12-26").text


OLD_SCHEMA = """
CREATE TABLE user (id INTEGER NOT NULL PRIMARY KEY, username VARCHAR(30) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
  timezone VARCHAR(64) NOT NULL, remind_at VARCHAR(5) NOT NULL, last_reminder DATE, last_nudge DATE, created_at DATETIME NOT NULL);
CREATE TABLE wish (id INTEGER NOT NULL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user (id), text VARCHAR(140) NOT NULL,
  year INTEGER NOT NULL, status VARCHAR(10) NOT NULL, started_on DATE, ended_on DATE);
CREATE TABLE oath (id INTEGER NOT NULL PRIMARY KEY, wish_id INTEGER NOT NULL REFERENCES wish (id), day DATE NOT NULL,
  kind VARCHAR(10) NOT NULL, typed_at DATETIME NOT NULL, UNIQUE (wish_id, day));
"""
