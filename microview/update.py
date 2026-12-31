"""Updates: ask GitHub for the newest release, and bring this copy of the app up to it.

The app is used in four ways. Each way has its own method to update, see install_kind():

    "installer"  The packed Windows program, MicroView.exe, in any folder. The app downloads
                 the setup program of the release and starts it for the folder of the app.
    "git"        The source files in a Git clone. The app runs "git pull --ff-only" there.
    "source"     The source files without Git, for example from a ZIP file. The app
                 downloads the source ZIP of the release and replaces the files in the folder.
    "manual"     Any other copy (installed with pip, or a folder that cannot be written).
                 The app cannot change it. It opens the download page in the browser.

The settings, the pictures and the projects of the user are in other folders (see
microview/paths.py). No function in this file touches them.

Safety rules of this file
    - Only addresses of the Micro View repository on github.com are read. An address from
      the answer of GitHub is checked before it is used.
    - The app starts a setup program only when GitHub gives its SHA-256 sum and the sum is
      correct. GitHub gives no sum for a source ZIP. The app checks its content instead.
    - A ZIP file can only write below the program folder. A file name that points
      outside it stops the update before one file is written.
    - Nothing here shows a window. The app (microview/app.py) asks the user first, and
      shows the progress and the errors.

Every failure is raised as UpdateError with a text that the app can show to the user.

Author: David Libby
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import __version__, paths

REPO = "Jellono/MicroView"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
# Every address that this file downloads from must start with this text.
TRUSTED = f"https://github.com/{REPO}/"
TIMEOUT = 10                              # seconds to wait for an answer of GitHub
CHUNK = 256 * 1024                        # bytes read at a time during a download
# The setup program of a release, for example MicroView-Setup-1.6.0.exe.
SETUP_NAME = re.compile(r"MicroView-Setup-\d+(?:\.\d+)*\.exe")
TAG = re.compile(r"v?(\d+(?:\.\d+)*)")
# Folders of the source ZIP whose files are kept when the user already has them. The
# sample project is a file that the user can have open, and can have changed.
KEEP_EXISTING = ("Sample Project",)


class UpdateError(Exception):
    """An update step failed. The text says what happened, in words for the user."""


class UpdateCancelled(UpdateError):
    """The user stopped a download."""


@dataclass(frozen=True)
class Release:
    """One release on GitHub.

    version     the version number without "v", for example "1.6.0"
    tag         the Git tag, for example "v1.6.0"
    page        the web page of the release
    notes       the text of the release
    setup_url   the address of the Windows setup program, or "" when the release has none
    setup_name  its file name
    setup_size  its size in bytes, or 0 when GitHub does not tell
    setup_sha   its SHA-256 sum in hexadecimal, or "" when GitHub does not tell
    source_url  the address of the source files as a ZIP file
    """
    version: str
    tag: str
    page: str = RELEASES_PAGE
    notes: str = ""
    setup_url: str = ""
    setup_name: str = ""
    setup_size: int = 0
    setup_sha: str = ""
    source_url: str = ""


# ------------------------------------------------------------ versions
def parse_version(text):
    """Return a version text such as "1.5.0" or "v1.5.0" as a tuple of numbers. Can raise ValueError."""
    m = TAG.fullmatch(str(text).strip())
    if not m:
        raise ValueError(f"not a version number: {text!r}")
    return tuple(int(n) for n in m.group(1).split("."))


def is_newer(latest, current=__version__):
    """True when the version latest is higher than the version current. "1.5" and "1.5.0" are equal."""
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


# ------------------------------------------------------------ the newest release
def read_release(data):
    """Return the Release that the answer of GitHub describes. Can raise UpdateError.

    data  the answer of the GitHub address "releases/latest", read from JSON. It is not
          trusted: a tag that is not a version number is refused, and an address that is
          not in the Micro View repository is ignored.
    """
    if not isinstance(data, dict):
        raise UpdateError("GitHub gave an answer that the app does not understand.")
    tag = str(data.get("tag_name", "")).strip()
    try:
        version = ".".join(str(n) for n in parse_version(tag))
    except ValueError:
        raise UpdateError("GitHub gave an answer that the app does not understand.") from None
    page = str(data.get("html_url", ""))
    setup = {}
    for asset in data.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name, url = str(asset.get("name", "")), str(asset.get("browser_download_url", ""))
        if SETUP_NAME.fullmatch(name) and url.startswith(TRUSTED + "releases/download/"):
            digest = str(asset.get("digest") or "")
            size = asset.get("size")
            setup = dict(setup_url=url, setup_name=name, setup_size=size if isinstance(size, int) else 0,
                         setup_sha=digest[7:].lower() if digest.startswith("sha256:") else "")
            break
    return Release(version=version, tag=tag, page=page if page.startswith(TRUSTED) else RELEASES_PAGE,
                   notes=str(data.get("body") or ""), source_url=f"{TRUSTED}archive/refs/tags/{tag}.zip", **setup)


def _open(url):
    """Open a web address of GitHub for reading. Can raise UpdateError.

    The address must be https. GitHub refuses a request without a User-Agent, so the app
    gives its name and version. No other data about the user or the computer is sent.
    """
    if not url.startswith("https://"):
        raise UpdateError("The address of the update is not a secure address.")
    request = urllib.request.Request(url, headers={"User-Agent": f"MicroView/{__version__}",
                                                   "Accept": "application/vnd.github+json"})
    try:
        return urllib.request.urlopen(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("GitHub has no release of Micro View yet.") from e
        if e.code in (403, 429):
            raise UpdateError("GitHub answers too many requests from this network. Try again in one hour.") from e
        raise UpdateError(f"GitHub answered with the error {e.code}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UpdateError("The app cannot reach GitHub. Check the internet connection.") from e


def latest_release(fetch=None):
    """Ask GitHub for the newest release of Micro View and return it as a Release. Can raise UpdateError.

    fetch  a function that gets the address and returns the answer as bytes. The tests give
           one, so they need no network. Without it the function reads from GitHub.

    This call needs the network and can take up to TIMEOUT seconds. Do not call it on the
    UI thread.
    """
    try:
        if fetch:
            raw = fetch(API_LATEST)
        else:
            with _open(API_LATEST) as answer:
                raw = answer.read(2_000_000)
        return read_release(json.loads(raw))
    except (ValueError, OSError) as e:    # not JSON, or the connection broke during the read
        raise UpdateError("The app cannot read the answer of GitHub.") from e


# ------------------------------------------------------------ this copy of the app
def is_frozen():
    """True in the packed program (MicroView.exe), False when Python runs the source files."""
    return bool(getattr(sys, "frozen", False))


def app_dir():
    """Return the folder that an update changes.

    In the packed program that is the folder of MicroView.exe. For the source files it is
    the folder that holds the microview package.
    """
    return Path(sys.executable).resolve().parent if is_frozen() else paths.PROGRAM_DIR


def install_kind(folder=None, frozen=None, windows=None):
    """Return how this copy of the app updates: "installer", "git", "source" or "manual".

    The three arguments are for the tests. Without them the function looks at the copy
    that runs. The top of this file explains the four answers.
    """
    folder = Path(folder) if folder else app_dir()
    frozen = is_frozen() if frozen is None else frozen
    windows = os.name == "nt" if windows is None else windows
    if frozen:
        return "installer" if windows else "manual"
    if (folder / ".git").exists() and shutil.which("git"):
        return "git"
    if (folder / "pyproject.toml").is_file() and (folder / "microview" / "__init__.py").is_file() \
            and os.access(folder, os.W_OK):
        return "source"
    return "manual"


# ------------------------------------------------------------ download
def download(url, target, size=0, sha256="", progress=None, cancelled=None, opener=None):
    """Download a file of the Micro View repository to target. Returns target. Can raise UpdateError.

    url        the address. It must be in the Micro View repository on github.com.
    target     the file to write. Its folder must exist.
    size       the expected size in bytes, or 0 when it is not known.
    sha256     the expected SHA-256 sum in hexadecimal, or "" when it is not known.
    progress   an optional function progress(bytes done, bytes in total). The total is 0
               when it is not known. It runs on the thread that called download().
    cancelled  an optional function that returns True when the user stopped the download.
               The function then raises UpdateCancelled.
    opener     a function that opens the address for reading. The tests give one.

    The data goes to a file with ".part" at the end of its name. The file gets its real
    name only after the size and the sum are right. So a file with the real name is
    always complete.
    """
    if not url.startswith(TRUSTED):
        raise UpdateError("The address of the update is not in the Micro View repository.")
    target = Path(target)
    part = target.with_name(target.name + ".part")
    done, sha = 0, hashlib.sha256()
    try:
        with (opener or _open)(url) as answer, open(part, "wb") as out:
            total = size or int(getattr(answer, "headers", {}).get("Content-Length") or 0)
            while True:
                if cancelled and cancelled():
                    raise UpdateCancelled("The download was stopped.")
                block = answer.read(CHUNK)
                if not block:
                    break
                out.write(block)
                sha.update(block)
                done += len(block)
                if progress:
                    progress(done, total)
        if size and done != size:
            raise UpdateError("The download is not complete. Try again.")
        if sha256 and sha.hexdigest() != sha256.lower():
            raise UpdateError("The downloaded file is not the file that GitHub published. It was removed.")
        os.replace(part, target)
        return target
    except (OSError, ValueError) as e:    # the disk is full, or the connection broke
        raise UpdateError(f"The download failed: {e}") from e
    finally:
        part.unlink(missing_ok=True)


# ------------------------------------------------------------ the three ways to update
def installer_command(setup, folder):
    """Return the command that starts the setup program for the folder of the app, as a list.

    /SILENT             shows the progress, but asks no questions.
    /DIR=               installs into the folder that the app runs from, also when that is
                        not the standard folder.
    /CLOSEAPPLICATIONS  closes a copy of the app that still runs from that folder.
    /RELAUNCH=1         tells the setup program to start the app again at the end
                        (see packaging/installer.iss).
    """
    return [str(setup), "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS", "/RELAUNCH=1", f"/DIR={folder}"]


def git_update(folder=None, run=subprocess.run):
    """Run "git pull --ff-only" in the folder of the app. Can raise UpdateError.

    Returns a dict:
        output        what Git printed
        requirements  True when requirements.txt changed. The user must then install
                      the needed Python packages again.

    --ff-only means that Git only moves forward to the newer files. It stops, and changes
    nothing, when the folder has commits of its own that GitHub does not have. Changed
    files that are not committed stay as they are, or Git stops when the update needs
    the same files.

    run is for the tests.
    """
    folder = Path(folder) if folder else app_dir()
    before = _requirements(folder)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")       # never wait for a password that nobody can type
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        done = run(["git", "-C", str(folder), "pull", "--ff-only"], capture_output=True, text=True,
                   timeout=180, env=env, creationflags=flags)
    except subprocess.TimeoutExpired as e:
        raise UpdateError("Git did not answer in three minutes.") from e
    except OSError as e:
        raise UpdateError(f"Git could not start: {e}") from e
    if done.returncode != 0:
        lines = [x for x in (done.stderr or done.stdout or "").strip().splitlines() if x.strip()]
        raise UpdateError("Git could not update the folder:\n\n" + "\n".join(lines[-6:]))
    return dict(output=(done.stdout or "").strip(), requirements=before != _requirements(folder))


def _requirements(folder):
    """Return the lines of requirements.txt in the folder, or [] when the file is not there.

    Spaces at the ends and empty lines are left out. So a copy with Windows line ends is
    equal to a copy with Unix line ends.
    """
    try:
        text = (Path(folder) / "requirements.txt").read_text("utf-8", errors="replace")
    except OSError:
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def _members(archive):
    """Return the files of a source ZIP as a list of (name in the ZIP, path below the top folder).

    GitHub puts all files of a source ZIP into one top folder, for example
    "MicroView-1.6.0/". That folder name is removed here. Raises UpdateError when the ZIP
    is not a source ZIP of Micro View, or when a name points outside the top folder.
    """
    found, tops = [], set()
    for name in archive.namelist():
        if name.endswith("/"):
            continue                      # a folder entry: folders are made when a file needs them
        parts = PurePosixPath(name).parts
        tops.add(parts[0])
        rest = parts[1:]
        if not rest or name.startswith("/") or "\\" in name \
                or any(p in ("", ".", "..") or ":" in p for p in parts):
            raise UpdateError("The update file has a file name that is not safe. Nothing was changed.")
        found.append((name, Path(*rest)))
    if len(tops) != 1 or Path("microview", "__init__.py") not in [p for _, p in found]:
        raise UpdateError("The update file is not a copy of Micro View. Nothing was changed.")
    return found


def apply_source(zip_path, folder=None):
    """Replace the source files in the folder of the app with the files of a source ZIP.

    zip_path  the source ZIP of a release, from download().
    folder    the folder to change. Without it: the folder of the app.

    Returns a dict:
        files         how many files were written
        requirements  True when requirements.txt changed. The user must then install
                      the needed Python packages again.

    The ZIP is checked as a whole before the first file is written: every name, and the
    data of every file. A file that the app no longer has stays in the folder: the
    function only writes, it never deletes. Each file is written under a temporary name
    and then renamed, so a file is never half written. Can raise UpdateError.
    """
    folder = Path(folder) if folder else app_dir()
    before = _requirements(folder)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            members = _members(archive)
            if archive.testzip() is not None:
                raise UpdateError("The update file is damaged. Nothing was changed.")
            written = 0
            for name, rel in members:
                out = folder / rel
                if rel.parts[0] in KEEP_EXISTING and out.exists():
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                temp = out.with_name(out.name + ".new")
                temp.write_bytes(archive.read(name))
                os.replace(temp, out)
                written += 1
    except zipfile.BadZipFile as e:
        raise UpdateError("The update file is damaged. Nothing was changed.") from e
    except OSError as e:
        raise UpdateError(f"The app could not write into its folder:\n\n{e}") from e
    return dict(files=written, requirements=before != _requirements(folder))


def restart_command():
    """Return (command, folder to start it in) that starts this copy of the app again."""
    if is_frozen():
        return [sys.executable], str(app_dir())
    return [sys.executable, "-m", "microview"], str(app_dir())
