"""Tests for the web search (microview/websearch.py): the choice of the engine and the copied picture.

No test opens a browser or changes the clipboard of this computer.

Author: David Libby
"""
import io
import subprocess
from types import SimpleNamespace

import pytest

pytest.importorskip("cv2")
import numpy as np  # noqa: E402  (must come after the check for OpenCV)
from PIL import Image  # noqa: E402

from microview import app, websearch  # noqa: E402


def test_google_is_the_default():
    assert websearch.DEFAULT == "Google"
    assert websearch.engine("Bing") == "Bing"


@pytest.mark.parametrize("name", ["", "Other engine", "google"])
def test_an_unknown_engine_gives_the_default(name):
    assert websearch.engine(name) == "Google"


def test_each_engine_has_a_safe_page_and_tells_how_to_paste():
    for page, hint in websearch.ENGINES.values():
        assert page.startswith("https://") and websearch.PASTE in hint


def test_a_large_picture_gets_smaller_and_keeps_its_shape():
    assert websearch.small(np.zeros((3000, 6000, 3), np.uint8)).shape == (800, 1600, 3)
    assert websearch.small(np.zeros((9000, 2, 3), np.uint8)).shape == (1600, 1, 3)


def test_a_small_picture_stays_as_it_is():
    img = np.zeros((480, 640, 3), np.uint8)
    assert websearch.small(img) is img


@pytest.mark.parametrize("kind", ["PNG", "BMP"])
def test_the_copied_picture_has_the_right_colours(kind):
    img = np.zeros((4, 6, 3), np.uint8)
    img[:] = (10, 20, 200)                # blue, green, red: OpenCV has the red last
    out = Image.open(io.BytesIO(websearch.encode(img, kind)))
    assert out.size == (6, 4) and out.convert("RGB").getpixel((0, 0)) == (200, 20, 10)


@pytest.fixture
def linux(monkeypatch):
    """Pretend that the system is Linux. Returns the list of programs that were started."""
    started = []
    monkeypatch.setattr(websearch, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(websearch, "os", SimpleNamespace(name="posix"))
    return started


def test_linux_tries_the_next_program_when_one_is_missing(linux, monkeypatch):
    def run(cmd, stdin, **_):
        """Only xclip is installed."""
        linux.append((cmd[0], stdin.read(4)))
        if cmd[0] == "wl-copy":
            raise FileNotFoundError
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, "run", run)
    websearch.copy(np.zeros((4, 4, 3), np.uint8))
    assert linux == [("wl-copy", b"\x89PNG"), ("xclip", b"\x89PNG")]


def test_linux_says_what_to_install_when_no_program_is_there(linux, monkeypatch):
    def run(cmd, **_):
        raise FileNotFoundError
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(OSError, match="xclip"):
        websearch.copy(np.zeros((4, 4, 3), np.uint8))


class Window:
    """Only the parts of the app that web_search() uses. Jobs run at once, as background() does."""

    def __init__(self, picture, connected=True):
        self.eng = SimpleNamespace(out=picture, still=None)
        self.cam = SimpleNamespace(connected=connected)
        self.engine = SimpleNamespace(get=lambda: "TinEye")
        self.root = SimpleNamespace(winfo_id=lambda: 7)
        self.said = []

    def say(self, text, warn=False, secs=5):
        self.said.append((text, warn))

    def record(self, action, detail=""):
        """The project log has its own tests."""

    def background(self, work, done):
        try:
            res = work()
        except OSError as e:
            return self.say(f"Failed: {e}", True)
        done(res)


@pytest.fixture
def opened(monkeypatch):
    """Returns the list of pages that the app opened. No browser starts and nothing is copied."""
    pages = []
    monkeypatch.setattr(app.paths, "open_path", pages.append)
    monkeypatch.setattr(websearch, "copy", lambda img, window: None)
    return pages


def test_the_button_opens_the_page_of_the_chosen_engine(opened):
    w = Window(np.zeros((4, 4, 3), np.uint8))
    app.App.web_search(w)
    assert opened == ["https://tineye.com/"] and websearch.PASTE in w.said[-1][0]


def test_the_page_stays_closed_when_the_copy_fails(opened, monkeypatch):
    def broken(img, window):
        raise OSError("no clipboard")
    monkeypatch.setattr(websearch, "copy", broken)
    w = Window(np.zeros((4, 4, 3), np.uint8))
    app.App.web_search(w)
    assert opened == [] and w.said == [("Failed: no clipboard", True)]


@pytest.mark.parametrize("w", [Window(None), Window(np.zeros((4, 4, 3), np.uint8), connected=False)])
def test_without_a_picture_nothing_opens(opened, w):
    app.App.web_search(w)
    assert opened == [] and w.said[-1][1]


def test_the_choice_stays_on_this_computer():
    assert "search_engine" in app.LOCAL_KEYS     # a project from someone else does not change it
