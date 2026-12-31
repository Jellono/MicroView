"""The log of the user actions in a project: who did what, and when.

How this file fits with the other files
    microview/app.py      calls entry() for each action of the user, and changes() to find the
                          settings that the user changed. It also shows the log in a window.
    microview/project.py  stores the entries in the project file, in the table "log".
    This file             knows nothing about the window and the project file. So the tests can
                          run it alone.

An entry is a tuple of four texts: the time, the user, the action and the detail.
The time has the offset to world time, for example "2026-12-31 09:30:00-05:00". So the order is
clear when people in different time zones work on one project.

The log is a record for people who work together. It is not a proof: a project is a normal
SQLite file, and a user with a database program can change it.

Author: David Libby
"""
import csv
import ctypes
import getpass
import os
from datetime import datetime

UNKNOWN = "unknown user"
COLUMNS = ("Time", "User", "Action", "Detail")
DETAIL_MAX = 500                          # longer details are cut, so a long note does not fill the window
# A spreadsheet reads a cell that starts with one of these characters as a formula.
FORMULA = ("=", "+", "-", "@", "\t", "\r")
# The names of the settings for the user, as the app shows them. A setting that is not here
# shows its own key, so a new setting is never missing from the log.
SETTINGS = {"device": "Camera", "res": "Resolution", "orient": "Rotation", "unit": "Unit", "cal": "Calibration",
            "fmt": "Picture format", "burn": "Marks in saved pictures", "clean": "Copy without marks",
            "color": "Colour of new marks", "tips": "Picture tips", "snap": "Snap to edges", "lens": "Lens correction",
            "alarm": "Alarm limit", "line_up": "Line up with the reference", "watch_limit": "Change for a snapshot",
            "compare": "Compare mode"}
ADJUSTMENTS = {"brightness": "Brightness", "contrast": "Contrast", "gamma": "Gamma", "saturation": "Colour",
               "sharpen": "Sharpen", "denoise": "Noise averaging", "clahe": "Local contrast", "wb": "White balance",
               "mode": "View mode", "peaking": "Focus peaking", "peak_level": "Peaking threshold"}
GUIDES = {"grid": "Grid", "cross": "Crosshair", "bar": "Scale bar"}
CONTROLS = {"exposure": "Exposure", "gain": "Gain", "white": "White balance", "focus": "Focus"}


# ------------------------------------------------------------ the user
def user_name():
    """Return the name of the user who is signed in to this computer.

    The name comes from the system and not from a variable such as USERNAME, because a user can
    set a variable to any text. Windows: GetUserNameW. Linux and macOS: the account of the
    process. When the system does not answer, the variables are better than no name.
    """
    try:
        name = _windows_user() if os.name == "nt" else _posix_user()
    except (OSError, AttributeError, ImportError, KeyError):
        name = ""
    if not name:
        try:
            name = getpass.getuser()
        except (OSError, ImportError, KeyError):         # no variable is set and the account has no name
            name = ""
    return name.strip() or UNKNOWN


def _windows_user():
    """Return the Windows user name, or "" when Windows does not answer."""
    size = ctypes.c_ulong(257)            # the longest user name is 256 characters, plus the end mark
    text = ctypes.create_unicode_buffer(size.value)
    return text.value if ctypes.windll.advapi32.GetUserNameW(text, ctypes.byref(size)) else ""


def _posix_user():
    """Return the user name on Linux and macOS. Raises KeyError when the account has no name."""
    import pwd                            # Windows does not have this module
    return pwd.getpwuid(os.getuid()).pw_name


# ------------------------------------------------------------ entries
def entry(user, action, detail="", now=None):
    """Return one entry: (time, user, action, detail). The time is now, or the datetime "now" of a test."""
    when = (now or datetime.now()).astimezone().isoformat(" ", "seconds")
    detail = " ".join(str(detail).split())               # one line, also for a note with several lines
    return when, user, action, detail if len(detail) <= DETAIL_MAX else detail[:DETAIL_MAX - 1] + "…"


def local_time(text):
    """Return the time of an entry in the time zone of this computer, without the offset."""
    try:
        return datetime.fromisoformat(text).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):          # changed by a different program
        return text


def find(entries, text="", user=""):
    """Return the entries that have the text in one of their four parts, and that are from the user.

    Capitals make no difference for the text. An empty text or user means: all.
    """
    text = text.lower().strip()
    return [e for e in entries if user in ("", e[1])
            and (not text or any(text in part.lower() for part in (local_time(e[0]), *e[1:])))]


def write_csv(path, entries):
    """Write entries to a CSV file for a spreadsheet, the oldest first. Can raise OSError.

    entries come with the newest first, as the window shows them. A text that a spreadsheet
    would run as a formula gets a ' in front.
    """
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for e in reversed(entries):
            w.writerow(["'" + part if part.startswith(FORMULA) else part for part in e])


# ------------------------------------------------------------ changed settings
def show(value):
    """Return a value of the settings as a short text."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:.4g}"
    if isinstance(value, (list, tuple)):
        return " / ".join(map(show, value))
    return str(value) if value not in ("", None) else "none"


def turned(value):
    """Return the rotation of the view, (quarter turns, mirrored), as text."""
    try:
        turns, mirrored = value
        return f"{turns % 4 * 90}°" + (", mirrored" if mirrored else "")
    except (TypeError, ValueError):
        return show(value)


def _pairs(old, new):
    """Return [(key, old value, new value)] for the keys that differ. A missing key gives None."""
    old, new = (d if isinstance(d, dict) else {} for d in (old, new))
    return [(k, old.get(k), new.get(k)) for k in dict.fromkeys([*old, *new]) if old.get(k) != new.get(k)]


def changes(old, new):
    """Return the differences between two sets of settings as [(action, detail)], for the log.

    old, new  dicts with the settings of the app. Both must come from JSON, so a tuple and a list
              with the same numbers are equal.
    """
    out = []
    for key, a, b in _pairs(old, new):
        if key in ("adj", "show"):
            names, action = (ADJUSTMENTS, "Picture adjusted") if key == "adj" else (GUIDES, "Setting changed")
            out += [(action, f"{names.get(k, k)}: {show(x)} → {show(y)}") for k, x, y in _pairs(a, b)]
        elif key == "cals":
            out += [_calibration(*p) for p in _pairs(a, b)]
        elif key == "controls":
            out += _controls(a, b)
        elif key == "camera_names":
            out += [("Camera named", y.get("name", "") if isinstance(y, dict) else "Name removed")
                    for _, _, y in _pairs(a, b)]
        else:
            text = turned if key == "orient" else show
            out.append(("Setting changed", f"{SETTINGS.get(key, key)}: {text(a)} → {text(b)}"))
    return out


def _calibration(name, old, new):
    """Return the (action, detail) for a calibration that was added, changed or removed."""
    if new is None:
        return "Calibration removed", name
    scale = new.get("mm_per_px") if isinstance(new, dict) else None
    return ("Calibration saved" if old is None else "Calibration changed",
            f"{name}: {show(scale)} mm per pixel" if scale else name)


def _controls(old, new):
    """Return [(action, detail)] for the changed controls of the cameras, such as the gain."""
    out = []
    for _, a, b in _pairs(old, new):
        if b is None:
            out.append(("Camera control changed", "All controls: default values"))
            continue
        for name, _, value in _pairs(a, b):
            if isinstance(value, list) and len(value) == 2:            # [value, automatic]
                value = "automatic" if value[1] else show(value[0])
            out.append(("Camera control changed", f"{CONTROLS.get(name, name)}: {show(value)}"))
    return out
