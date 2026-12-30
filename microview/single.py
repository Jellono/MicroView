"""One Micro View window for each settings folder.

Only one program can use the microscope at a time, and each window saves the full settings
file. So a second window gets no picture, and it can replace a new calibration of the first
one. A second start therefore shows the window that is already open, and then ends.

Two small files in the settings folder do this, with no network and no extra package:

    microview.lock   The open window holds a lock on this file. The system removes the lock
                     when the program ends, also after a crash. So the file can stay in the
                     folder: only the lock counts, not the file.
    microview.show   A second start writes this file to ask for the window. The open window
                     looks for it a few times each second, deletes it and comes to the front.
                     The deleted file is the answer to the second start.

Copies with different settings folders (MICROVIEW_HOME) do not know of each other.

Author: David Libby
"""
import ctypes
import errno
import os
import time
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

LOCK_NAME = "microview.lock"
SHOW_NAME = "microview.show"
# The errors that say "a different program holds the lock".
HELD = (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK)
# The results of OneWindow.start().
MINE, SHOWN, BUSY = "mine", "shown", "busy"


class OneWindow:
    """The right of this program to be the one window of a settings folder.

        folder   the settings folder.
        fd       the open lock file, or None when this program does not hold the lock.
    """

    def __init__(self, folder):
        """folder is the settings folder. This only notes it: start() gets the lock."""
        self.folder, self.fd = Path(folder), None

    def claim(self):
        """Try to get the lock. Returns False only when a different program holds it.

        A folder that cannot be written, or a disk without locks, must not stop the app.
        The result is then True, and the app runs without this protection.
        """
        if self.fd is not None:
            return True
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.folder / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            return True
        try:
            if os.name == "nt":
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            return e.errno not in HELD
        self.fd = fd
        self.asked()                      # an old request is not for this window
        return True

    def release(self):
        """Give the lock back. A program that waits in start() can then open its window."""
        if self.fd is not None:
            os.close(self.fd)             # this also removes the lock
            self.fd = None

    def start(self, wait=10.0):
        """Find out what this start of the program must do.

        Returns one of these:
            MINE   no window is open: open one.
            SHOWN  a window is open, and it came to the front: end.
            BUSY   a window is open, but it did not answer in "wait" seconds.
        The other program can also end during the wait, for example when an update starts
        the app again. The result is then MINE.
        """
        if self.claim():
            return MINE
        if os.name == "nt":
            # Windows lets only the program that the user started last take the front.
            # This passes that right to the open window (-1 means: to any program).
            try:
                ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_uint32(0xFFFFFFFF))
            except (AttributeError, OSError):
                pass
        show, end, written = self.folder / SHOW_NAME, time.monotonic() + wait, False
        while time.monotonic() < end:
            if not written:
                try:
                    show.write_text("", "utf-8")
                    written = True
                except OSError:
                    pass                  # the open window is deleting an earlier request: try again
            elif not show.exists():
                return SHOWN
            time.sleep(0.1)
            if self.claim():
                return MINE
        try:
            show.unlink(missing_ok=True)  # no old request for later
        except OSError:
            pass
        return BUSY

    def asked(self):
        """True when a second start asked for the window. The request is then answered."""
        if self.fd is None:               # not the window that a second start looks for
            return False
        try:
            (self.folder / SHOW_NAME).unlink()
            return True
        except OSError:                   # no request, or it is still being written
            return False
