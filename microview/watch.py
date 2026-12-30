"""Watch the live picture and tell when to take a snapshot, because enough of it changed.

The app gives a frame to Watch.look() some times each second. look() compares it with the view
of the last snapshot and says "now" when these rules are all true:

1. More of the picture changed than the limit of the user, in percent. The comparison is with
   the last snapshot and not with the last frame, so a slow change adds up.
2. The picture is still again. A hand that puts an object below the lens also changes the
   picture, and a snapshot of the hand helps nobody. The wait also gives a microscope with
   autofocus the time to focus. A picture that never becomes still gives a snapshot after
   LONGEST seconds, so the app does not miss the change.
3. The picture is not the view from the start again. So the app does not save the empty table
   each time the user takes an object away.

This module knows nothing about cameras, files or windows, so the tests can use drawn pictures
and their own clock.

Author: David Libby
"""
import cv2

from .analysis import differs, grey

EVERY = 0.2          # seconds between two looks. More looks cost time and find nothing more.
WIDTH = 320          # the width of the small copies. Noise disappears in them, and they compare fast.
LEVEL = 20           # how much the brightness of a point must differ (0 to 255) to count as changed
STILL = 0.5          # percent. Less change than this between two looks is a still picture.
REST = 1.0           # seconds that the picture must be still before the snapshot
LONGEST = 5.0        # seconds after which a picture that moves all the time gives a snapshot
LIMITS = 0.5, 99.0   # the lowest and the highest limit in percent. Below 0.5, noise gives snapshots.


def read_limit(text):
    """Return the limit in percent that the user typed, or None when it is not a number in LIMITS."""
    try:
        v = float(text.strip().rstrip("%").replace(",", "."))
    except ValueError:
        return None
    return v if LIMITS[0] <= v <= LIMITS[1] else None


def small(frame):
    """Return a small grey copy of a frame with little noise."""
    h = max(8, round(WIDTH * frame.shape[0] / frame.shape[1]))
    return cv2.GaussianBlur(cv2.resize(grey(frame), (WIDTH, h), interpolation=cv2.INTER_AREA), (5, 5), 0)


def change(a, b):
    """Return how much of the picture differs between two small copies, in percent."""
    mask = differs(a, b, LEVEL)
    return 100.0 * cv2.countNonZero(mask) / mask.size


class Watch:
    """One watch, from the click on Start watching to the click on Stop.

    limit   the limit in percent. The app can change it while the watch runs.
    now     the change since the last snapshot in percent, for the user.
    saved   the number of snapshots. The app counts them, because a snapshot can fail.
    """

    def __init__(self, limit):
        """limit is the change that gives a snapshot, in percent."""
        self.limit, self.now, self.saved = limit, 0.0, 0
        self.restart()

    def restart(self):
        """Forget all views. The next frame is the new start. For another camera or another picture size."""
        self.start = self.base = self.last = None     # the views of the start, of the last snapshot, of the last look
        self.moved = 0.0                  # when the picture moved last
        self.since = None                 # when the change went above the limit, or None
        self.now = 0.0

    def pause(self):
        """The live picture is away for some time. Keep the views, but start the waiting times again."""
        self.last = self.since = None

    def look(self, frame, now):
        """Look at a frame. Return True when the app must take a snapshot now.

        frame   the live picture, before the adjustments, so a slider is not a change.
        now     the time in seconds. It must not go back.
        """
        view = small(frame)
        if self.base is None:
            self.start = self.base = view
        if self.last is None or change(view, self.last) > STILL:
            self.moved = now
        self.last = view
        self.now = change(view, self.base)
        if self.now <= self.limit:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        still = now - self.moved >= REST
        if not still and now - self.since < LONGEST:
            return False
        self.base, self.since = view, None
        return not (still and change(view, self.start) <= self.limit)
