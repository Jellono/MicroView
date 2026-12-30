"""Where Micro View keeps its files, and how it hands a file to the operating system.

The app never writes into its own program folder. That folder can be read-only (for
example under "Program Files"), and it is shared by all users of the computer. Each user
gets these places instead:

    data folder      the settings file and the log file
                       Windows  %APPDATA%\\MicroView
                       macOS    ~/Library/Application Support/MicroView
                       Linux    $XDG_CONFIG_HOME/MicroView, or ~/.config/MicroView
    capture folder   snapshots and videos that are not in a project: Pictures/MicroView
    project folder   where the dialogs for project files start: Documents/MicroView

The user can change all three in the app (Project > File locations). The capture folder and
the project folder are normal settings. The data folder cannot be a setting, because the
settings file is in it. So a move of the data folder writes a small pointer file,
location.json, into the default data folder. data_dir() reads that file.

The environment variable MICROVIEW_HOME overrules the data folder. Use it for a portable
copy on a USB stick, or to keep a test away from the real settings.

Author: David Libby
"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAME = "MicroView"
SETTINGS_NAME = "settings.json"
LOG_NAME = "microview.log"
POINTER_NAME = "location.json"
ENV_HOME = "MICROVIEW_HOME"
# The program folder: the one that holds the microview package. Until version 1.1 the
# settings and the log were here, under the names below. migrate() moves them over.
PROGRAM_DIR = Path(__file__).resolve().parent.parent
OLD_SETTINGS = PROGRAM_DIR / "microscope_settings.json"

# Windows "known folders". Windows can move Documents and Pictures (OneDrive does this),
# so the app asks Windows where they are and does not assume the user folder.
_KNOWN = {"Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB"}


def _known_folder(name):
    """Return the Windows known folder "Documents" or "Pictures" as a Path, or None when Windows does not tell."""
    class GUID(ctypes.Structure):
        """The 16 bytes of a Windows folder id."""
        _fields_ = [("b", ctypes.c_ubyte * 16)]
    try:
        guid, out = GUID(), ctypes.c_wchar_p()
        ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p("{" + _KNOWN[name] + "}"), ctypes.byref(guid))
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0:
            return None
        path = Path(out.value)
        ctypes.windll.ole32.CoTaskMemFree(out)
        return path
    except (AttributeError, OSError, TypeError):
        return None


def user_folder(name):
    """Return the user's "Documents" or "Pictures" folder, or None when this account has none."""
    found = _known_folder(name) if os.name == "nt" else None
    if found is None:
        found = Path.home() / name
    return found if found.is_dir() else None


def default_data_dir():
    """Return the standard data folder of this user on this system. The folder need not exist yet."""
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Roaming") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / APP_NAME


def data_dir():
    """Return the data folder in use: MICROVIEW_HOME, else the folder the user chose, else the standard one."""
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).expanduser()
    try:
        chosen = json.loads((default_data_dir() / POINTER_NAME).read_text("utf-8")).get("data")
        if chosen and Path(chosen).is_dir():
            return Path(chosen)
    except (OSError, ValueError, AttributeError):
        pass                              # no pointer file, or it cannot be read: the standard folder
    return default_data_dir()


def data_dir_fixed():
    """True when MICROVIEW_HOME sets the data folder. The app then cannot move it."""
    return bool(os.environ.get(ENV_HOME))


def settings_file():
    """Return the path of the settings file. The file can be missing."""
    return data_dir() / SETTINGS_NAME


def log_file():
    """Return the path of the log file. The file can be missing."""
    return data_dir() / LOG_NAME


def default_captures():
    """Return the standard capture folder: Pictures/MicroView. The folder need not exist yet.

    An account without a Pictures folder (some Linux systems) gets MicroView/Captures in the home folder.
    """
    base = user_folder("Pictures")
    return base / APP_NAME if base else Path.home() / APP_NAME / "Captures"


def default_projects():
    """Return the standard folder for project files: Documents/MicroView. The folder need not exist yet.

    An account without a Documents folder gets MicroView/Projects in the home folder.
    """
    base = user_folder("Documents")
    return base / APP_NAME if base else Path.home() / APP_NAME / "Projects"


def migrate():
    """Bring the settings of a version before 1.2 into the data folder. Returns True when it did.

    Those versions kept microscope_settings.json in the program folder. The file is copied,
    not moved, so an older copy of the app still works. Nothing happens when the data folder
    already has settings. The old settings hold the full path of the old capture folder, so
    the user keeps the same captures.
    """
    new = settings_file()
    try:
        if new.exists() or not OLD_SETTINGS.is_file():
            return False
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(OLD_SETTINGS, new)
        return True
    except OSError:
        return False


def move_data_dir(target):
    """Make target the data folder and copy the settings there. Returns the new folder. Can raise OSError.

    The log file is not copied: the app holds it open, and a new one starts in the new
    folder at the next start. The pointer file is removed when the target is the standard
    folder again.
    """
    target, old = Path(target), data_dir()
    target.mkdir(parents=True, exist_ok=True)
    probe = target / ".microview_write_test"          # fail now, not at the next save
    probe.write_text("", "utf-8")
    probe.unlink()
    if (old / SETTINGS_NAME).is_file() and not (target / SETTINGS_NAME).exists():
        shutil.copy2(old / SETTINGS_NAME, target / SETTINGS_NAME)
    pointer = default_data_dir() / POINTER_NAME
    if target.resolve() == default_data_dir().resolve():
        pointer.unlink(missing_ok=True)
    else:
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text(json.dumps({"data": str(target)}, indent=2), "utf-8")
    return target


def screens(root):
    """Return the screens that are connected now, each as (left, top, right, bottom) in pixels.

    Windows gives one rectangle for each monitor. A second monitor at the left of the main
    one has negative numbers. On other systems, and when Windows does not answer, the
    result is one rectangle for the screen that Tk reports.
    """
    found = []
    if os.name == "nt":
        try:
            from ctypes import wintypes
            proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

            def each(monitor, dc, rect, data):
                """Windows calls this for each screen. Keep its rectangle, and return 1 to get the next one."""
                r = rect.contents
                found.append((r.left, r.top, r.right, r.bottom))
                return 1

            ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(each), 0)
        except (AttributeError, OSError):
            found = []
    return found or [(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())]


def fit_geometry(geometry, screens, default=(1360, 860)):
    """Return a Tk geometry text that puts the window on a screen that exists.

    geometry  the saved text: "WIDTHxHEIGHT" or "WIDTHxHEIGHT+X+Y". X and Y can be negative.
    screens   the connected screens, from screens(). The first one is the main screen.

    The saved position is kept when the top of the window (the strip with the title bar)
    is on one of the screens for at least 120 pixels of its width. The user can then see
    and move the window. In all other cases the window goes to the centre of the main
    screen. That happens when the window was last on a monitor that is gone now.
    The size never exceeds the screen that the window is on.
    """
    m = re.fullmatch(r"(\d+)x(\d+)(?:\+?(-?\d+)\+?(-?\d+))?", geometry.strip().replace("+-", "-"))
    w, h = (int(m.group(1)), int(m.group(2))) if m else default
    x, y = (int(m.group(3)), int(m.group(4))) if m and m.group(3) is not None else (None, None)
    home = None
    if x is not None:
        for left, top, right, bottom in screens:
            seen = min(x + w, right) - max(x, left)           # how much of the title bar is on this screen
            if seen >= min(120, w) and top - 8 <= y <= bottom - 60:
                home = (left, top, right, bottom)
                break
    if home is None:                      # no saved position, or it is on a screen that is gone
        left, top, right, bottom = screens[0]
        w, h = min(w, right - left), min(h, bottom - top - 40)
        x, y = left + (right - left - w) // 2, top + max(0, (bottom - top - h) // 3)
    else:
        w, h = min(w, home[2] - home[0]), min(h, home[3] - home[1])
    return f"{w}x{h}+{x}+{y}"


def open_path(path, verb="open"):
    """Open a file or folder in its standard program, or print a file with verb "print". Can raise OSError.

    Windows has one call for both. macOS and Linux have a program to open ("open",
    "xdg-open") and a program to print ("lp").
    """
    path = str(path)
    if os.name == "nt":
        return os.startfile(path) if verb == "open" else os.startfile(path, verb)
    if verb == "print":
        cmd = ["lp", path]
    else:
        cmd = ["open" if sys.platform == "darwin" else "xdg-open", path]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError as e:        # the helper program is not installed
        raise OSError(f"'{cmd[0]}' is not available on this computer") from e


def reveal(path):
    """Show a file in the file manager, selected where the system can do that. Can raise OSError."""
    path = Path(path)
    if os.name == "nt":
        subprocess.Popen(f'explorer /select,"{path}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        open_path(path.parent)            # Linux file managers have no common "select" option
