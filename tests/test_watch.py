"""Tests for the snapshot at a change (microview/watch.py), with drawn pictures and a clock of the test.

Author: David Libby
"""
from types import SimpleNamespace

import pytest

pytest.importorskip("cv2")
import numpy as np  # noqa: E402  (must come after the check for OpenCV)

from microview import app, watch  # noqa: E402


def view(*boxes, light=0, seed=0):
    """Return a grey table of 640x480 with noise, and one dark box for each (x, y, width, height)."""
    img = np.full((480, 640, 3), 150 + light, np.int16)
    for x, y, w, h in boxes:
        img[y:y + h, x:x + w] = 50
    img += np.random.default_rng(seed).integers(-6, 7, img.shape, dtype=np.int16)
    return img.clip(0, 255).astype(np.uint8)


EMPTY, PART, OTHER = (), ((200, 150, 200, 200),), ((50, 50, 150, 300),)      # each part covers about 13 to 15 %


class Run:
    """A watch with a clock. show() gives it views for some seconds and returns the times of the snapshots."""

    def __init__(self, limit=5.0):
        self.w, self.t = watch.Watch(limit), 100.0

    def show(self, secs, boxes):
        """boxes is the boxes of a view, or a function that gives them for the number of the look."""
        out = []
        for i in range(round(secs / watch.EVERY)):
            self.t += watch.EVERY
            if self.w.look(view(*(boxes(i) if callable(boxes) else boxes), seed=i), self.t):
                out.append(i * watch.EVERY)
        return out


def test_a_still_picture_gives_no_snapshot():
    r = Run(watch.LIMITS[0])
    assert r.show(20, EMPTY) == [] and r.w.now == 0


def test_a_new_part_gives_one_snapshot_after_the_picture_is_still():
    r = Run()
    r.show(2, EMPTY)
    times = r.show(10, PART)
    assert len(times) == 1 and watch.REST <= times[0] < watch.REST + 0.5


def test_a_moving_part_waits_until_it_stops():
    r = Run()
    r.show(2, EMPTY)
    assert r.show(3, lambda i: ((20 * i, 150, 200, 200),)) == []
    assert len(r.show(3, PART)) == 1


def test_a_picture_that_never_stops_gives_a_snapshot_after_the_longest_wait():
    r = Run()
    r.show(2, EMPTY)
    times = r.show(12, lambda i: ((17 * i % 400, 5 * i, 200, 150),))
    assert len(times) == 2 and times[0] == pytest.approx(watch.LONGEST, abs=0.5)


def test_the_empty_view_is_not_saved_again_but_the_next_part_is():
    r = Run()
    r.show(2, EMPTY)
    assert [len(r.show(4, v)) for v in (PART, EMPTY, OTHER, EMPTY, OTHER)] == [1, 0, 1, 0, 1]


def test_a_small_change_does_not_count():
    r = Run(20.0)
    r.show(2, EMPTY)
    assert r.show(4, PART) == [] and 10 < r.w.now < 20


def test_slow_changes_add_up():
    r = Run()
    assert len(r.show(20, lambda i: ((100, 100, 3 * i + 1, 150),))) >= 2


def test_a_short_shadow_gives_no_snapshot():
    r = Run()
    r.show(2, EMPTY)
    assert r.show(0.6, PART) + r.show(4, EMPTY) == []


def test_after_a_pause_the_picture_must_be_still_again():
    r = Run()
    r.show(2, EMPTY)
    r.w.pause()
    times = r.show(4, PART)
    assert len(times) == 1 and times[0] >= watch.REST


@pytest.mark.parametrize("text,value", [("5", 5.0), (" 2,5 % ", 2.5), ("99", 99.0), ("0", None), ("100", None),
                                        ("", None), ("a", None), ("nan", None), ("-3", None)])
def test_read_limit(text, value):
    assert watch.read_limit(text) == value


class Window:
    """The parts of the app that toggle_watch() and step_watch() use."""
    toggle_watch, step_watch, show_watch = app.App.toggle_watch, app.App.step_watch, app.App.show_watch

    def __init__(self, limit="5", path="a.png"):
        self.watch = self.watch_key = self.stack = self.stitch = self.joining = None
        self.watch_next, self.said, self.path, self.snaps, self.text = 0.0, [], path, 0, ""
        self.eng = SimpleNamespace(oriented=view(), still=None, orient=(0, False))
        self.cam = SimpleNamespace(connected=True, source=("1", "Test"))
        self.watch_box = SimpleNamespace(get=lambda: limit)
        self.watch_btn = SimpleNamespace(cget=lambda k: self.text,
                                         config=lambda text, style: setattr(self, "text", text))

    def say(self, text, warn=False, secs=5):
        self.said.append((text, warn))

    def record(self, action, detail=""):
        """The project log has its own tests."""

    def snap(self, done=None, why=""):
        self.snaps += 1
        return self.path and SimpleNamespace(name=self.path)

    def look(self, clock, secs):
        for _ in range(round(secs / watch.EVERY)):
            clock[0] += watch.EVERY + 0.001
            if self.watch:                # as tick() does
                self.step_watch()


@pytest.fixture
def clock(monkeypatch):
    """Replace the clock of the app with one that the test sets."""
    now = [100.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(time=lambda: now[0], monotonic=lambda: now[0]))
    return now


def test_the_window_saves_and_counts(clock):
    w = Window()
    w.toggle_watch()
    w.look(clock, 2)
    w.eng.oriented = view(*PART)
    w.look(clock, 4)
    assert w.snaps == w.watch.saved == 1 and "1 saved" in w.text
    w.toggle_watch()
    assert w.watch is None and w.text == "Start watching" and w.said[-1][0].endswith("1 picture saved")


def test_a_wrong_limit_does_not_start(clock):
    w = Window(limit="0")
    w.toggle_watch()
    assert w.watch is None and w.said[-1][1]


@pytest.mark.parametrize("name,value", [("stack", {}), ("stitch", {}), ("joining", "x")])
def test_the_watch_pauses_during_other_work(clock, name, value):
    w = Window()
    w.toggle_watch()
    w.look(clock, 2)
    setattr(w, name, value)
    w.eng.oriented = view(*PART)
    w.look(clock, 10)
    assert w.snaps == 0 and "paused" in w.text


def test_a_frozen_picture_and_a_lost_camera_pause_the_watch(clock):
    w = Window()
    w.toggle_watch()
    w.look(clock, 2)
    w.eng.oriented, w.eng.still = view(*PART), view()
    w.look(clock, 10)
    w.eng.still, w.cam.connected = None, False
    w.look(clock, 10)
    assert w.snaps == 0
    w.cam.connected = True
    w.look(clock, 3)
    assert w.snaps == 1


def test_another_camera_or_rotation_is_a_new_start(clock):
    w = Window()
    w.toggle_watch()
    w.look(clock, 2)
    w.cam.source, w.eng.oriented = ("2", "Other"), view(*PART)
    w.look(clock, 5)
    w.eng.orient, w.eng.oriented = (1, False), np.rot90(view(*OTHER)).copy()
    w.look(clock, 5)
    assert w.snaps == 0


def test_a_missing_folder_stops_the_watch(clock):
    w = Window(path=None)
    w.toggle_watch()
    w.look(clock, 2)
    w.eng.oriented = view(*PART)
    w.look(clock, 10)
    assert w.snaps == 1 and w.watch is None and w.text == "Start watching"
