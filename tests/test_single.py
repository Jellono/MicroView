"""Tests for the rule "one window for each settings folder". No test opens a window or a camera.

A second program is a real Python process, because the lock is between programs.

Author: David Libby
"""
import errno
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from microview import single

ROOT = Path(__file__).resolve().parent.parent
# The open window: it takes the lock, says so, and answers requests when it gets "answer".
OPEN = """
import sys, time
from microview import single
w = single.OneWindow(sys.argv[1])
print(w.claim(), flush=True)
while True:
    if sys.argv[2] == "answer" and w.asked():
        print("shown", flush=True)
    time.sleep(0.02)
"""


@pytest.fixture
def open_window(tmp_path):
    """Return a function that starts a second program with the lock on tmp_path. It is ended after the test."""
    running = []

    def start(mode):
        p = subprocess.Popen([sys.executable, "-c", OPEN, str(tmp_path), mode], cwd=ROOT,
                             stdout=subprocess.PIPE, text=True)
        running.append(p)
        assert p.stdout.readline().strip() == "True"
        return p
    yield start
    for p in running:
        p.kill()
        p.wait(10)
        p.stdout.close()


def test_the_first_start_opens_a_window(tmp_path):
    w = single.OneWindow(tmp_path / "new folder")
    assert w.start(0) == single.MINE
    assert w.fd is not None
    w.release()


def test_a_second_start_shows_the_open_window(tmp_path, open_window):
    p = open_window("answer")
    w = single.OneWindow(tmp_path)
    assert w.start(10) == single.SHOWN
    assert p.stdout.readline().strip() == "shown"
    assert w.fd is None
    assert p.poll() is None                       # the first window keeps running


def test_an_open_window_that_does_not_answer(tmp_path, open_window):
    open_window("silent")
    assert single.OneWindow(tmp_path).start(0.5) == single.BUSY
    assert not (tmp_path / single.SHOW_NAME).exists()


def test_the_app_starts_after_a_crash(tmp_path, open_window):
    p = open_window("silent")
    p.kill()
    p.wait(10)
    assert (tmp_path / single.LOCK_NAME).exists()  # the file stays, only the lock is gone
    w = single.OneWindow(tmp_path)
    assert w.start(5) == single.MINE
    w.release()


def test_a_start_waits_for_a_window_that_closes(tmp_path):
    """An update starts the new version while the old one is still closing."""
    old, new = single.OneWindow(tmp_path), single.OneWindow(tmp_path)
    assert old.claim()
    t = threading.Timer(0.4, old.release)
    t.start()
    assert new.start(10) == single.MINE
    t.join()
    new.release()


def test_an_old_request_does_not_count(tmp_path):
    (tmp_path / single.SHOW_NAME).write_text("")
    w = single.OneWindow(tmp_path)
    assert w.claim() and not w.asked()
    w.release()


def test_only_the_open_window_answers(tmp_path):
    (tmp_path / single.SHOW_NAME).write_text("")
    assert not single.OneWindow(tmp_path).asked()
    assert (tmp_path / single.SHOW_NAME).exists()


def test_different_settings_folders_do_not_block_each_other(tmp_path):
    a, b = single.OneWindow(tmp_path / "a"), single.OneWindow(tmp_path / "b")
    assert a.claim() and b.claim()
    a.release()
    b.release()


def test_a_folder_that_cannot_be_used_does_not_stop_the_app(tmp_path):
    (tmp_path / "file").write_text("")
    w = single.OneWindow(tmp_path / "file")
    assert w.start(0) == single.MINE and w.fd is None


def test_a_disk_without_locks_does_not_stop_the_app(tmp_path, monkeypatch):
    def no_locks(*a):
        raise OSError(errno.ENOSYS, "no locks")
    if os.name == "nt":
        monkeypatch.setattr(single.msvcrt, "locking", no_locks)
    else:
        monkeypatch.setattr(single.fcntl, "flock", no_locks)
    w = single.OneWindow(tmp_path)
    assert w.start(0) == single.MINE and w.fd is None


# ------------------------------------------------------------ the start of the app
@pytest.fixture
def app(tmp_path, monkeypatch):
    """The app module with a settings folder in tmp_path, and without a real window."""
    pytest.importorskip("cv2")
    from microview import app
    monkeypatch.setenv("MICROVIEW_HOME", str(tmp_path))
    monkeypatch.setattr(app.paths, "migrate", lambda: False)
    monkeypatch.setattr(app.sys, "argv", ["microview"])
    monkeypatch.setattr(app, "SETTINGS_FILE", app.SETTINGS_FILE)
    monkeypatch.setattr(app, "LOG_FILE", app.LOG_FILE)

    def no_window(*a, **k):
        raise AssertionError("a second window opened")
    monkeypatch.setattr(app, "App", no_window)
    return app


def test_main_ends_when_the_open_window_came_to_the_front(app, tmp_path, open_window):
    open_window("answer")
    (tmp_path / "settings.json").write_text('{"cal": "First"}')
    before = time.time()
    app.main()
    assert time.time() - before < 9
    assert (tmp_path / "settings.json").read_text() == '{"cal": "First"}'
    assert not (tmp_path / "microview.log").exists()


def test_the_self_test_runs_while_a_window_is_open(app, monkeypatch, open_window):
    open_window("silent")
    monkeypatch.setattr(app.sys, "argv", ["microview", "--self-test"])
    monkeypatch.setattr(app, "self_test", lambda report: 0)
    with pytest.raises(SystemExit) as end:
        app.main()
    assert end.value.code == 0


def test_the_message_for_a_camera_in_use_is_the_same(app):
    source = Path(app.__file__).read_text("utf-8")
    assert "\"Can't open the camera: is another program using it?\"" in source
