"""Project files for Micro View.

A project is one SQLite file (*.mvproj). It holds the user's settings and every
picture, video and other file of the project, so the whole job moves as one file.

The app works on real files, so each open project has a work folder in the
temporary folder. restore() fills it from the project and sync() takes new and
changed files back in. The project file is always the master copy.

How this file fits with the other files
    microview/app.py  is the app. It opens a Project, points its capture folder at
                    the work folder, and calls restore(), sync(), add(), export(),
                    delete() and backup(). It also keeps its settings in the project.
    This file       knows nothing about the user interface. It only reads and
                    writes the project file and the work folder.

Main parts, in order
    1. Constants    the file extension, the file marker, the chunk size, the
                    file types, and the database layout (SCHEMA).
    2. Helpers      kind_of, fmt_size, clean_name, free_path and _thumb.
    3. Project      one open project file: name, notes and settings first, then
                    the files, then the log, backup and close.

Projects from other people
    A project file can come from anyone, so its content is not trusted. The names of its
    files become paths on this computer. A name such as "../x" would lead out of the work
    folder. So __init__() gives each unsafe name a safe one before anything uses it, and
    the functions that write or delete a file check the name again (see _place()).

Threads
    The app calls a Project from the UI thread and from its one file-work thread.
    Both use the same SQLite connection, so every database call holds self.lock.
    A large file is stored and written piece by piece, and the lock is free between two
    pieces. So the window never waits for a whole video. One thread stores the files, so
    no other call changes a file in the meantime.

Author: David Libby
"""
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path

from .pictures import open_picture

EXT = ".mvproj"
APP_ID = 0x4D56504A                       # marks the file as a Micro View project
CHUNK = 4 << 20                           # files are stored in 4 MB pieces, so a long video is no problem
PICTURES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}
VIDEOS = {".mp4", ".avi", ".mov", ".mkv", ".wmv"}
# Characters that a file name on Windows cannot have. A colon also opens a hidden part of a file there.
BAD_CHARS = re.compile(r'[<>:"|?*]')
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
# Names that Windows gives to devices, also with an extension: "nul.txt" is the device NUL.
DEVICES = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3])"
                     r" *(\..*)?", re.IGNORECASE)

# The database layout. It has four tables. The fourth one, "log", is in LOG_TABLE below.
#   meta    one row per named value: the project name, the creation date, the notes
#           and the settings (as one JSON text).
#   files   one row per file. "name" is the path inside the project, with forward
#           slashes. "size" and "mtime" (nanoseconds) describe the copy that is stored,
#           so sync() can tell if the file in the work folder is newer. "thumb" is a
#           small JPEG for pictures, so the app can show a preview without reading
#           the whole file.
#   chunks  the bytes of each file, cut into pieces of CHUNK bytes. "seq" gives the
#           order. SQLite limits the size of one value, and one large value also needs
#           that much memory, so a long video is stored as many small rows instead.
#           ON DELETE CASCADE removes the pieces when the file row goes (this needs
#           PRAGMA foreign_keys = ON on each connection). WITHOUT ROWID stores the
#           rows in primary-key order, so reading a file back in order is fast.
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE files (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, size INTEGER NOT NULL,
                    mtime INTEGER NOT NULL, added TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', thumb BLOB);
CREATE TABLE chunks (file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, seq INTEGER NOT NULL,
                     data BLOB NOT NULL, PRIMARY KEY (file_id, seq)) WITHOUT ROWID;
"""
# The log of the user actions, see microview/actionlog.py. AUTOINCREMENT never gives a number again.
# A project of version 1.8.2 or older has no such table. It gets one with its first entry, and an
# older version of the app ignores the table.
LOG_TABLE = """
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, user TEXT NOT NULL,
                                action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')
"""


class ProjectError(Exception):
    """A project file problem that the app shows to the user. The message is a short plain sentence part."""
    pass


def kind_of(name):
    """Return the kind of a file from its extension: "Picture", "Video" or "Other"."""
    ext = Path(name).suffix.lower()
    return "Picture" if ext in PICTURES else "Video" if ext in VIDEOS else "Other"


def fmt_size(n):
    """Return a byte count as text for the user, for example "12 bytes", "3.4 MB" or "1.25 GB"."""
    for unit in ("bytes", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.2f} GB"


def clean_name(name, windows=os.name == "nt"):
    """Return a name for a file inside a project that cannot lead out of its folder.

    name     the path inside the project, with forward slashes. It is not trusted.
    windows  True also applies the rules of Windows for file names. The tests set it.

    A safe name comes back without a change. So "clean_name(x) == x" tells if x is safe.
    A project of a Linux computer can have a name that is only not possible on Windows,
    for example "10:30.png". It becomes "10_30.png" there.
    """
    name = str(name)
    if windows:
        name = name.replace("\\", "/")
    parts = []
    for part in name.split("/"):
        part = CONTROL_CHARS.sub("_", part)
        if windows:
            part = BAD_CHARS.sub("_", part).rstrip(". ")      # Windows ignores dots and spaces at the end
            if DEVICES.fullmatch(part):
                part = "_" + part
        if part not in ("", ".", ".."):
            parts.append(part)
    return "/".join(parts) or "file"


def free_path(folder, name):
    """Return a path in folder that is not in use yet: name, then name (2), name (3)...

    The app uses this so that an import or an export never writes over an existing file.
    """
    p, n = Path(folder) / name, 2
    while p.exists():
        p = Path(folder) / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return p


def _thumb(path):
    """Return a small JPEG preview of a picture file, as bytes.

    Returns None for a file that is not a picture, and for a picture that cannot be read.
    The preview fits in 240 x 150 pixels and keeps the shape of the picture.
    """
    if kind_of(path.name) != "Picture":
        return None
    try:
        with open_picture(path) as im:
            im.thumbnail((240, 150))
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=80)
            return out.getvalue()
    except OSError:
        return None


class Project:
    """One open project file (*.mvproj) and its work folder.

    Attributes
        path     the project file, as a full path.
        work     the work folder in the temporary folder. The app saves captures here.
        db       the SQLite connection. Use it only while you hold lock.
        lock     guards db. The UI thread and the file-work thread share the connection.
        removed  True after a file was deleted, so close() knows to shrink the file.

    Each write runs in its own transaction ("with self.lock, self.db"), so a crash
    cannot leave half of a file in the project.
    """

    def __init__(self, path, create=False):
        """Open a project file, or make a new one.

        path    the project file.
        create  True makes a new, empty project. A file that is already at path is deleted first.

        Raises ProjectError when the file is missing or is not a Micro View project.
        This does not make the work folder. restore(), add() and the app do that.
        """
        self.path = Path(path).resolve()
        self.lock = threading.RLock()     # the UI thread and the file thread share one connection
        self.removed = False
        if create:
            self.path.unlink(missing_ok=True)
        elif not self.path.is_file():
            raise ProjectError("the file was not found")
        # check_same_thread=False lets the two threads use one connection. self.lock makes that safe.
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        # A new file gets the tables and the marker APP_ID in its header. An existing file must
        # carry that marker. A file that is not a database at all raises DatabaseError on the
        # first statement. In both failure cases, close the connection so the file is not held open.
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            if create:
                self.db.executescript(SCHEMA + f"PRAGMA application_id = {APP_ID}; PRAGMA user_version = 1;")
                self.set("name", self.path.stem)
                self.set("created", datetime.now().strftime("%Y-%m-%d %H:%M"))
            elif self.db.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
                raise ProjectError("this is not a Micro View project")
            else:
                self._clean_names()
                self._drop_loose_pieces()
        except sqlite3.DatabaseError as e:
            self.db.close()
            raise ProjectError("this is not a Micro View project") from e
        except ProjectError:
            self.db.close()
            raise
        # The work folder name comes from the project path, so the same project always gets the
        # same folder. Files left there after a crash are found again on the next open. The path
        # is made lower case first because Windows paths do not depend on case.
        key = hashlib.sha1(str(self.path).lower().encode("utf-8")).hexdigest()[:16]
        self.work = Path(tempfile.gettempdir()) / "MicroView" / key

    def _clean_names(self):
        """Give each file with an unsafe name a safe name that is not in use. The data stays."""
        names = [r[0] for r in self.db.execute("SELECT name FROM files")]
        used = {str(n).lower() for n in names}
        with self.db:
            for old in names:
                new = clean_name(old)
                if new == old:
                    continue
                path, n = Path(new), 2
                while new.lower() in used:
                    new = path.with_name(f"{path.stem} ({n}){path.suffix}").as_posix()
                    n += 1
                used.add(new.lower())
                self.db.execute("UPDATE files SET name = ? WHERE name = ?", (new, old))

    @staticmethod
    def _place(folder, name):
        """Return the path of a project file below folder. Raises ProjectError when the name leads out of it."""
        if clean_name(name) != name:
            raise ProjectError(f"the file name {name!r} is not safe")
        return Path(folder) / name

    def _drop_loose_pieces(self):
        """Remove pieces without a file. A crash during store() can leave them."""
        loose = "FROM chunks WHERE file_id NOT IN (SELECT id FROM files)"
        if self.db.execute(f"SELECT 1 {loose} LIMIT 1").fetchone():
            with self.db:
                self.db.execute(f"DELETE {loose}")

    # ---- name, notes and settings
    def get(self, key, default=""):
        """Return the text stored under key in the meta table, or default when there is none."""
        with self.lock:
            row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set(self, key, value):
        """Store the text value under key in the meta table. Replaces an older value."""
        with self.lock, self.db:
            self.db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                            (key, value))

    @property
    def name(self):
        """The project name for the user. Falls back to the file name without its extension."""
        return self.get("name") or self.path.stem

    @property
    def settings(self):
        """The app settings saved in the project, as a dict.

        Reading returns an empty dict when nothing is saved or the saved text is damaged.
        Writing stores the given dict as JSON text.
        """
        try:
            saved = json.loads(self.get("settings", "{}"))
            return saved if isinstance(saved, dict) else {}
        except ValueError:
            return {}

    @settings.setter
    def settings(self, cfg):
        """Store the dict cfg as the settings of the project. It must hold only values that JSON can store."""
        self.set("settings", json.dumps(cfg, ensure_ascii=False))

    # ---- files
    def files(self):
        """Return one dict per file: name, kind, size, added and note. Newest first, then by name."""
        with self.lock:
            rows = self.db.execute("SELECT name, kind, size, added, note FROM files ORDER BY added DESC, name")
            return [dict(zip(("name", "kind", "size", "added", "note"), r)) for r in rows]

    def stats(self):
        """Return (number of files, total bytes of the files)."""
        with self.lock:
            return self.db.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM files").fetchone()

    def thumb(self, name):
        """Return the JPEG preview of a file as bytes, or None when the file has no preview."""
        with self.lock:
            row = self.db.execute("SELECT thumb FROM files WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None

    def set_note(self, name, note):
        """Store the user's note for one file."""
        with self.lock, self.db:
            self.db.execute("UPDATE files SET note = ? WHERE name = ?", (note, name))

    def store(self, name, path):
        """Put one file from disk into the project, replacing an older copy.

        name  the name of the file inside the project (a path relative to the work folder).
        path  the file on disk, as a Path.

        Returns True when the file is stored. Returns False when the file cannot be read now.
        The caller then tries again on a later sync().
        """
        # The new pieces get a file number that no file has yet. They stay invisible until the last
        # step gives this number to the file. So the project has the complete older copy until the
        # new copy is complete, also after a crash, and the lock is free between two pieces.
        fid = seq = 0
        try:
            st, thumb = path.stat(), _thumb(path)
            with open(path, "rb") as fh:
                while data := fh.read(CHUNK):                 # memory use stays at CHUNK bytes
                    fid = self._add_piece(fid, seq, data)
                    seq += 1
            with self.lock, self.db:
                row = self.db.execute("SELECT id FROM files WHERE name = ?", (name,)).fetchone()
                fid = fid or self._free_id()                  # an empty file has no pieces
                # A file that is already known keeps its "added" time and its note.
                if row:
                    self.db.execute("DELETE FROM chunks WHERE file_id = ?", row)
                    self.db.execute("UPDATE files SET id = ?, size = ?, mtime = ?, thumb = ? WHERE id = ?",
                                    (fid, st.st_size, st.st_mtime_ns, thumb, row[0]))
                else:
                    self.db.execute(
                        "INSERT INTO files (id, name, kind, size, mtime, added, thumb) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (fid, name, kind_of(name), st.st_size, st.st_mtime_ns,
                         datetime.now().strftime("%Y-%m-%d %H:%M:%S"), thumb))
            return True
        except BaseException as e:
            if seq:
                with self.lock, self.db:
                    self.db.execute("DELETE FROM chunks WHERE file_id = ?", (fid,))
            if isinstance(e, OSError):    # still being written, or open in another program: try again later
                return False
            raise

    def _free_id(self):
        """Return a file number that no file and no piece uses. The caller holds the lock."""
        return self.db.execute("SELECT MAX((SELECT COALESCE(MAX(id), 0) FROM files), "
                               "(SELECT COALESCE(MAX(file_id), 0) FROM chunks)) + 1").fetchone()[0]

    def _add_piece(self, fid, seq, data):
        """Store one piece of a file that is not in the files table yet. Returns the file number.

        fid  the file number, or 0 for the first piece. The function then takes a free one.
        """
        with self.lock:
            # SQLite must accept a piece without a file for this one statement. The setting can
            # only change outside a transaction, and the lock keeps the other thread away.
            self.db.execute("PRAGMA foreign_keys = OFF")
            try:
                with self.db:
                    fid = fid or self._free_id()
                    self.db.execute("INSERT INTO chunks VALUES (?, ?, ?)", (fid, seq, data))
            finally:
                self.db.execute("PRAGMA foreign_keys = ON")
        return fid

    def _write(self, name, target):
        """Write one file of the project to the path target, piece by piece.

        Makes the folder of target when it is missing. Returns the stored modification time
        (nanoseconds), so the caller can set it on the new file.
        Raises ProjectError when the project has no file with this name.
        """
        with self.lock:
            row = self.db.execute("SELECT id, mtime FROM files WHERE name = ?", (name,)).fetchone()
        if not row:
            raise ProjectError(f"{name} is not in the project")
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as fh:
            seq = -1
            while True:                   # the lock is free while the disk works
                with self.lock:
                    piece = self.db.execute("SELECT seq, data FROM chunks WHERE file_id = ? AND seq > ? "
                                            "ORDER BY seq LIMIT 1", (row[0], seq)).fetchone()
                if piece is None:
                    break
                seq = piece[0]
                fh.write(piece[1])
        return row[1]

    def restore(self):
        """Write the files that are missing from the work folder.

        A file that is already in the work folder is left alone. It can be newer than the
        stored copy (for example after a crash), and sync() takes it in later.
        """
        # A work folder can be left from an earlier project file that had the same path
        # (the file was replaced, or a new project took its name). Its pictures must never
        # show up in this project. Each project has its own id, and a small tag file next
        # to the work folder says which project filled it. When the tag does not match,
        # throw the folder away and start clean.
        ident = self.get("id")
        if not ident:
            ident = uuid.uuid4().hex
            self.set("id", ident)
        tag = self.work.with_name(self.work.name + ".id")
        try:
            same = tag.read_text("utf-8") == ident
        except OSError:
            same = False
        if not same:
            shutil.rmtree(self.work, ignore_errors=True)
        self.work.mkdir(parents=True, exist_ok=True)
        tag.write_text(ident, "utf-8")
        for f in self.files():
            target = self._place(self.work, f["name"])
            if not target.exists():
                # sync() compares size and modification time. Give the new file the stored
                # time. Some file systems round the time, so read it back and store the value
                # the disk really holds. Without this, sync() would store every file again.
                mtime = self._write(f["name"], target)
                os.utime(target, ns=(mtime, mtime))
                now = target.stat().st_mtime_ns       # keep sync() from seeing it as changed
                if now != mtime:
                    with self.lock, self.db:
                        self.db.execute("UPDATE files SET mtime = ? WHERE name = ?", (now, f["name"]))

    def sync(self, skip=()):
        """Take new and changed files from the work folder into the project.

        skip  paths to leave out, for example a video that is still being recorded.

        Returns the number of files that were stored. A file is new or changed when its
        size or modification time differs from the stored values. Files in sub-folders
        are included, and their name keeps the folder part with forward slashes.
        Empty files and *.tmp files are left out, because a program is still writing them.
        A file that was deleted from the work folder stays in the project. Only delete()
        removes a file from the project.
        """
        # store() returns True or False, which counts as 1 or 0
        return sum(self.store(name, p) for name, p in self._changed(skip))

    def pending(self, skip=()):
        """Return how many files of the work folder are not stored in the project yet. Changes nothing."""
        return len(self._changed(skip))

    def _changed(self, skip=()):
        """Return [(name, path)] for the files of the work folder that sync() has to store."""
        if not self.work.is_dir():
            return []
        # Read all stored sizes and times once. This is faster than one query per file.
        with self.lock:
            known = {r[0]: (r[1], r[2]) for r in self.db.execute("SELECT name, size, mtime FROM files")}
        out = []
        for p in sorted(self.work.rglob("*")):
            try:
                if p in skip or not p.is_file() or p.suffix == ".tmp":
                    continue
                st = p.stat()
            except OSError:
                continue
            name = p.relative_to(self.work).as_posix()
            if st.st_size and known.get(name) != (st.st_size, st.st_mtime_ns):
                out.append((name, p))
        return out

    def add(self, paths):
        """Import files from anywhere on the computer. Returns the names they got.

        Each file is copied into the work folder first, under a name that is not in use,
        and then stored. The source file is not changed. A file that cannot be stored now
        is not in the returned list, but its copy stays in the work folder for the next sync().
        """
        self.work.mkdir(parents=True, exist_ok=True)
        names = []
        for src in map(Path, paths):
            target = free_path(self.work, src.name)
            shutil.copy2(src, target)
            if self.store(target.name, target):
                names.append(target.name)
        return names

    def export(self, names, folder):
        """Write files out to a folder, never over an existing file. Returns how many.

        The files come from the project file, not from the work folder. A name with a
        folder part keeps that folder under the target folder. Each new file gets the
        stored modification time.
        """
        for name in names:
            wanted = self._place(folder, name)
            target = free_path(wanted.parent, wanted.name)
            mtime = self._write(name, target)
            os.utime(target, ns=(mtime, mtime))
        return len(names)

    def delete(self, names):
        """Remove files from the project. Returns the names that could not be removed.

        The work-folder copy goes first. If Windows refuses (another program has the file
        open), the file also stays in the project, so the two do not disagree. After the
        row is deleted, an empty sub-folder in the work folder is removed too.
        """
        failed = []
        for name in names:
            path = self._place(self.work, name)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                failed.append(name)       # open in another program
                continue
            with self.lock, self.db:
                self.db.execute("DELETE FROM files WHERE name = ?", (name,))
            self.removed = True
            parent = path.parent
            if parent != self.work and not any(parent.iterdir()):
                parent.rmdir()
        return failed

    # ---- the log of the user actions
    def add_log(self, entry):
        """Add one entry of actionlog.entry() to the log. There is no function to change or remove an entry."""
        with self.lock, self.db:
            self.db.execute(LOG_TABLE)
            self.db.execute("INSERT INTO log (time, user, action, detail) VALUES (?, ?, ?, ?)", entry)

    def log(self):
        """Return all entries of the log as tuples (time, user, action, detail), the newest first."""
        with self.lock:
            if not self.db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'log'").fetchone():
                return []                 # a project of an older version, without an entry yet
            rows = self.db.execute("SELECT time, user, action, detail FROM log ORDER BY id DESC").fetchall()
        return [tuple(map(str, r)) for r in rows]

    def backup(self, target):
        """Save a complete copy of the project file to the path target. Replaces a file that is there.

        This uses the SQLite backup function, not a file copy, so the copy is complete and
        correct even while the project is open.
        """
        Path(target).unlink(missing_ok=True)
        with self.lock:
            copy = sqlite3.connect(str(target))
            try:
                self.db.backup(copy)
            finally:
                copy.close()

    def close(self, clear=False):
        """Close the file. clear also removes the work folder; do that only after a good sync().

        The work folder can hold files that are not in the project yet. Removing it before
        a sync() loses them. Do not use the Project after this call.
        """
        # SQLite does not shrink the file when rows are deleted. VACUUM writes the file again
        # without the free space. It is slow on a large project, so it runs only when needed.
        # A failure here costs only disk space, so it is ignored.
        with self.lock:
            try:
                if self.removed:          # give the space of deleted files back
                    self.db.execute("VACUUM")
            except sqlite3.Error:
                pass
            self.db.close()
        if clear:
            shutil.rmtree(self.work, ignore_errors=True)
            self.work.with_name(self.work.name + ".id").unlink(missing_ok=True)
