"""Tests for the faster functions: the results stay the same, and the window does not wait for a file.

Author: David Libby
"""
import sqlite3
import time
import types

import cv2
import numpy as np
import pytest
from PIL import Image

from microview import project
from microview.project import Project

app = pytest.importorskip("microview.app")


def noise(h=120, w=160):
    """Return a picture with soft and sharp parts."""
    small = np.random.default_rng(3).integers(0, 255, (h // 8, w // 8, 3), np.uint8)
    img = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    img[:, : w // 3] = np.random.default_rng(4).integers(0, 255, (h, w // 3, 3), np.uint8)
    return img


# ---- the picture functions
@pytest.mark.parametrize("level", [5, 40.0, 40.5, 119.9])
def test_focus_peaking_marks_the_same_pixels_as_before(level):
    img = noise()
    before = img.copy()
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    edge = cv2.convertScaleAbs(cv2.Laplacian(g, cv2.CV_16S, ksize=3))
    wanted = img.copy()
    wanted[edge > level] = (40, 40, 255)
    out = app.adjust(img, app.DEFAULT_ADJ | {"peaking": True, "peak_level": level})
    assert (wanted != img).any() and np.array_equal(out, wanted) and np.array_equal(img, before)
    assert np.array_equal(app.peaking_picture(img.shape), np.full(img.shape, (40, 40, 255), np.uint8))


def test_the_focus_number_is_the_same_as_before():
    img = noise()
    h, w = img.shape[:2]
    g = cv2.cvtColor(img[h // 4:h * 3 // 4, w // 4:w * 3 // 4], cv2.COLOR_BGR2GRAY)
    assert app.focus_score(img) == pytest.approx(float(cv2.Laplacian(g, cv2.CV_16S).std()) ** 2)


# ---- the gallery
def test_the_gallery_reads_each_picture_only_one_time(tmp_path, monkeypatch):
    for n in ("a.png", "b.jpg"):
        Image.new("RGB", (400, 300), "#336699").save(tmp_path / n)
    reads, real, jobs = [], Image.open, []
    monkeypatch.setattr(app.Image, "open", lambda p, *a, **k: reads.append(p) or real(p, *a, **k))
    w = types.SimpleNamespace(cfg={"folder": str(tmp_path)}, small={}, background=lambda work, done: jobs.append(work))

    def fill():
        app.App.refresh_gallery(w)
        return jobs.pop()()
    first = fill()
    assert len(first) == len(reads) == 2 and max(first[0][1].size) <= 124
    assert [p for p, _ in fill()] == [p for p, _ in first] and len(reads) == 2
    Image.new("RGB", (500, 300)).save(tmp_path / "a.png")     # a changed file is read again
    assert len(fill()) == 2 and len(reads) == 3
    (tmp_path / "b.jpg").unlink()
    assert len(fill()) == len(w.small) == 1                   # nothing stays in memory for a file that is gone


# ---- large files in a project
@pytest.fixture
def proj(temp_home, monkeypatch):
    """An empty project that stores files in pieces of 100 bytes."""
    monkeypatch.setattr(project, "CHUNK", 100)
    p = Project(temp_home / "job.mvproj", create=True)
    p.restore()
    yield p
    p.close(clear=True)


def pieces(p):
    """Return how many pieces the project has."""
    return p.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]


def test_a_file_in_many_pieces_comes_back_equal(proj, temp_home):
    for size in (0, 1, 100, 101, 950):
        data = bytes(i % 251 for i in range(size))
        (temp_home / "x.bin").write_bytes(data)
        assert proj.store("x.bin", temp_home / "x.bin")
        proj._write("x.bin", temp_home / "back.bin")
        assert (temp_home / "back.bin").read_bytes() == data and pieces(proj) == -(-size // 100)
    assert len(proj.files()) == 1


def test_a_new_copy_keeps_the_note_and_the_time(proj, temp_home):
    (temp_home / "x.bin").write_bytes(b"1" * 250)
    proj.store("x.bin", temp_home / "x.bin")
    proj.set_note("x.bin", "my note")
    added = proj.files()[0]["added"]
    (temp_home / "x.bin").write_bytes(b"2" * 350)
    proj.store("x.bin", temp_home / "x.bin")
    f = proj.files()[0]
    assert (f["note"], f["added"], f["size"], pieces(proj)) == ("my note", added, 350, 4)


class Watched:
    """A file object that calls a function before each piece is read."""

    def __init__(self, fh, call):
        self.fh, self.call = fh, call

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.fh.close()

    def read(self, n):
        self.call()
        return self.fh.read(n)


def test_the_lock_is_free_between_two_pieces_and_the_old_copy_is_complete(proj, temp_home, monkeypatch):
    import threading
    path = temp_home / "x.bin"
    path.write_bytes(b"1" * 500)
    proj.store("x.bin", path)
    path.write_bytes(b"2" * 700)
    seen = []

    def other_thread():
        def use():
            if proj.lock.acquire(timeout=2):
                proj.lock.release()
                proj._write("x.bin", temp_home / "now.bin")
                seen.append((temp_home / "now.bin").read_bytes())
        t = threading.Thread(target=use)
        t.start()
        t.join(5)
    monkeypatch.setattr(project, "open", lambda p, mode: Watched(open(p, mode), other_thread) if p == path
                        else open(p, mode), raising=False)
    assert proj.store("x.bin", path)
    assert seen == [b"1" * 500] * 8


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_a_read_that_fails_leaves_the_old_copy(proj, temp_home, monkeypatch, error):
    path, count = temp_home / "x.bin", []
    path.write_bytes(b"1" * 500)
    proj.store("x.bin", path)

    def fail():
        count.append(1)
        if len(count) == 3:
            raise error
    monkeypatch.setattr(project, "open", lambda p, mode: Watched(open(p, mode), fail), raising=False)
    if error is OSError:
        assert proj.store("x.bin", path) is False
    else:
        with pytest.raises(error):
            proj.store("x.bin", path)
    assert pieces(proj) == 5 and proj.db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_pieces_of_a_crash_go_away_at_the_next_open(temp_home):
    p = Project(temp_home / "job.mvproj", create=True)
    (temp_home / "x.bin").write_bytes(b"data")
    p.store("x.bin", temp_home / "x.bin")
    p._add_piece(0, 0, b"loose")
    p.close()
    p = Project(temp_home / "job.mvproj")
    assert pieces(p) == 1 and len(p.files()) == 1
    p.close()
    db = sqlite3.connect(temp_home / "job.mvproj")
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute(
        "PRAGMA foreign_key_check").fetchall()
    db.close()


# ---- the loop of the window
@pytest.mark.parametrize("work, wait", [(0.0, 15), (0.010, 5), (0.050, 2)])
def test_the_drawing_time_is_a_part_of_the_wait(monkeypatch, work, wait):
    clock, waits = [0.0], []
    monkeypatch.setattr(app.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(app, "log", types.SimpleNamespace(exception=lambda *a: None))

    class Queue:
        """The first look at the queue takes the time of the work."""

        def get_nowait(self):
            clock[0] += work
            raise ValueError("stop here")
    w = types.SimpleNamespace(closing=False, uiq=Queue(), say=lambda *a, **k: None, tick=None,
                              root=types.SimpleNamespace(after=lambda ms, f: waits.append(ms)))
    app.App.tick(w)
    assert len(waits) == 1 and abs(waits[0] - wait) <= 1 and time.time() > 0
