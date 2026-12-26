# NorthStar

Set a goal and a target date, then type the goal by hand every morning in its calendar.
Keep the streak, and the success % climbs.

## The flow

1. Sign up with an email and password.
2. On the homepage, choose "Set a goal". Choose a category (or enter your own under "Other"), then add a title, a description and a target date.
3. The goal appears on the homepage with an "Open calendar" button. Its calendar runs up to the target date.
4. Click today in the calendar. A new page opens, where you type the goal's description in the box. A preview of it lights up letter by letter as you type.

## The rules

| Part | Rule |
| --- | --- |
| Calendar | Each date opens on its own page. Only today can be filled. Future dates are locked, and past dates show whether you typed the goal in the morning, late, or not at all. |
| Typing | Pasting, dropping and dictating whole sentences are blocked. Capital letters and extra spaces don't matter. |
| Morning | 4 AM to noon counts fully. Later the same day (until 4 AM) saves the streak but adds no %. |
| Success % | Starts at 10% and rises after every 3 mornings, with bigger rises for back-to-back streaks. A perfect streak reaches 100% on the target date, so short goals move in bigger steps. Changing the target date recalculates it. |
| Missing | Every 3 missed days in a row takes away about five rises, and never more than 15%. The day a goal starts never counts as missed. |
| Comeback | After a drop, 3 mornings in a row win back everything lost, plus the normal rise. |
| Target date | At least 3 days away, so there is time for a full streak. |
| Goals | Up to 3 active at once, each with its own calendar. Any others wait. |
| Reminders | A notification at the time you choose (7 AM to begin with), and one nudge at 11 AM, only if a goal is still not typed. The goal itself is never shown in the notification. |

The success % measures how steadily you type your goal. It isn't a prediction.

All the numbers are at the top of `northstar/rules.py`.

## Run it on your computer

You need Python 3.11 or newer.

**Windows, the easy way:** double-click `start.bat`. It sets everything up the first time, then opens
http://localhost:5050 in your browser. Keep its window open while you use the app.

**Windows, by hand**

```
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run.py
```

**Mac or Linux**

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
```

Open http://localhost:5000. Reminders work on that computer while `run.py` is running.

## Put it online

Phones only allow notifications from an `https://` address, so phone reminders need the app to be hosted.
Any host that runs Python continuously and gives you a disk that is kept will do. Start it with
`python run.py` and set:

| Setting | Value |
| --- | --- |
| `HOST` | `0.0.0.0` |
| `HTTPS` | `1` (only when the host provides https in front of the app) |
| `DATA_DIR` | a folder on the kept disk |
| `VAPID_CONTACT` | `mailto:` and an address the notification services can reach you at |
| `PORT` | usually set by the host |

Run one copy of the app, not several. `DATA_DIR` holds the database, the login key and the
notification key. Back it up and keep it private.

On iPhone and iPad, open the site in Safari, tap Share, then Add to Home Screen, and turn on reminders from there.

## Good to know

- Emails aren't checked with a confirmation message, because the app doesn't send email.
- Accounts made before emails were added still log in with their username.

## Other commands

- Reset a forgotten password: `flask --app northstar reset-password EMAIL`
- Run the checks: `pip install -r requirements-dev.txt`, then `python -m pytest`

The Baloo 2 font is under the SIL Open Font License (`northstar/static/baloo-2-LICENSE.txt`).
