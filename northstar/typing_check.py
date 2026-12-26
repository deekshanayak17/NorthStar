"""Server side of "type it, don't paste it".

The page blocks paste, drop and bulk inserts. The server cannot see the
keyboard, so it checks what it can: the words match, the time taken is humanly
possible, and there were enough separate inputs. A determined person with
developer tools can still cheat, and only cheats themselves.
"""
import unicodedata

SECONDS_PER_CHARACTER = 0.03
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


def normalise(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).translate(_QUOTES).split()).lower()


def problem(wish: str, typed: str, seconds: float, inputs: int) -> str | None:
    want = normalise(wish)
    if normalise(typed) != want:
        return "That doesn't match your goal yet. Type it exactly as it is written."
    if seconds < len(want) * SECONDS_PER_CHARACTER or inputs < len(want.split()):
        return "That was too fast to be typed. Type your goal by hand, one word at a time."
    return None
