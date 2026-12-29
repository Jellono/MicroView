"""Tests for the names that the user gives to cameras. No test opens a window or a real camera.

Author: David Libby
"""
import types

import pytest

pytest.importorskip("cv2")

from microview import app  # (must come after the check for OpenCV)

ONE, TWO = ("vid_349c&pid_3601", "HD video  "), ("vid_0ac8&pid_3420", "H1612 Camera")
IDENTS = {ONE[1]: ONE[0], TWO[1]: TWO[0]}
NAMED = {TWO[0]: {"name": "Round one", "usb": TWO[1]}}


class Var:
    """Stands in for a Tk variable."""
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def window(names=None, source=TWO, connected=True, idents=IDENTS, device=TWO[1]):
    """An App without a window: only the parts that the camera names use."""
    a = app.App.__new__(app.App)
    a.cfg = {"camera_names": dict(names or {}), "cals": {}}
    a.cam = types.SimpleNamespace(source=source, connected=connected, idents=idents, names=list(idents))
    a.dev, a.dev_shown, a.root, a.said, a.saved, a.used = Var(device), Var(), None, [], 0, 0
    a.dev_box = types.SimpleNamespace(configure=lambda values: setattr(a, "values", values), current=lambda: a.row)
    a.say = lambda text, *r, **k: a.said.append(text)
    a.save_settings = lambda: setattr(a, "saved", a.saved + 1)
    a.reconfigure = lambda: setattr(a, "used", a.used + 1)
    return a


def answer(monkeypatch, *texts):
    """Give these answers to the question for the name. Returns the error messages that the user saw."""
    texts, errors = list(texts), []
    monkeypatch.setattr(app.simpledialog, "askstring", lambda *a, **k: texts.pop(0))
    monkeypatch.setattr(app.messagebox, "showerror", lambda title, text, **k: errors.append(text))
    return errors


# ------------------------------------------------------------ the name to show
@pytest.mark.parametrize("names, shown", [
    ({}, "H1612 Camera"), (NAMED, "Round one"),
    ({TWO[0]: {"name": ""}}, "H1612 Camera"), ({TWO[0]: {"name": 5}}, "H1612 Camera"),     # a file edited by hand
    ({TWO[0]: "Round one"}, "H1612 Camera"), ({TWO[0]: {}}, "H1612 Camera")])
def test_the_name_to_show(names, shown):
    assert app.camera_label(names, *TWO) == shown


def test_the_name_stays_when_the_camera_is_not_connected():
    a = window(NAMED, idents={})
    assert a.camera_text(TWO[1]) == "Round one"
    assert a.camera_text(ONE[1]) == ONE[1]
    assert a.camera_text(app.AUTO) == app.AUTO


# ------------------------------------------------------------ give a name
def test_a_new_name(monkeypatch):
    a = window()
    assert answer(monkeypatch, "  Round   one ") == []
    a.name_camera()
    assert a.cfg["camera_names"] == NAMED and a.saved == 1
    assert a.dev_shown.get() == "Round one"
    assert a.dev.get() == TWO[1]                  # the camera in use does not change


@pytest.mark.parametrize("text", ["", "   ", "H1612 Camera"])
def test_back_to_the_usb_name(monkeypatch, text):
    a = window(NAMED)
    answer(monkeypatch, text)
    a.name_camera()
    assert a.cfg["camera_names"] == {} and a.dev_shown.get() == TWO[1] and a.saved == 1


def test_cancel_changes_nothing(monkeypatch):
    a = window(NAMED)
    answer(monkeypatch, None)
    a.name_camera()
    assert a.cfg["camera_names"] == NAMED and a.saved == 0


@pytest.mark.parametrize("text", ["round ONE", "h1612 camera", app.AUTO, "x" * (app.CAMERA_NAME_MAX + 1)])
def test_a_name_that_is_not_possible_is_asked_again(monkeypatch, text):
    a = window(NAMED, source=ONE)
    errors = answer(monkeypatch, text, "Flat one")
    a.name_camera()
    assert len(errors) == 1 and a.cfg["camera_names"][ONE[0]]["name"] == "Flat one"


def test_the_name_of_a_disconnected_camera_is_also_taken():
    assert app.camera_name_problem("Round one", *ONE, NAMED, {ONE[1]: ONE[0]})
    assert app.camera_name_problem("Round one", *TWO, NAMED, IDENTS) == ""        # its own name


@pytest.mark.parametrize("source, connected", [(("", ""), False), (TWO, False)])
def test_no_name_without_a_picture(monkeypatch, source, connected):
    a = window(source=source, connected=connected)
    answer(monkeypatch)                           # a question would fail here
    a.name_camera()
    assert a.said == ["Connect the camera first. Then you can give it a name."] and a.saved == 0


# ------------------------------------------------------------ the camera list
def test_the_list_shows_the_names_and_uses_the_usb_name():
    a = window(NAMED, device=app.AUTO)
    a.fill_dev()
    assert a.values == [app.AUTO, ONE[1], "Round one"]
    a.row = 2
    a.pick_dev()
    assert a.dev.get() == TWO[1] and a.used == 1
    a.row = -1                                    # nothing picked
    a.pick_dev()
    assert a.used == 1


def test_the_camera_thread_tells_which_camera_has_which_id(monkeypatch):
    path = r"\\?\usb#vid_0ac8&pid_3420&mi_00#8&3#{guid}\global"
    monkeypatch.setattr(app, "list_cameras", lambda: [("Same", path), ("Same", path.replace("0ac8", "1234"))])
    cam = app.Camera("Same", "640x480")
    assert cam._find() == 0
    assert cam.idents == {"Same": TWO[0]} and cam.found[0] == TWO[0]


# ------------------------------------------------------------ the messages and the settings
def test_the_calibration_message_shows_the_names():
    a = window(NAMED, source=ONE)
    a.cfg["cals"] = {"Default": {"mm_per_px": 1, "res": "64x48", "camera": TWO[0], "camera_name": TWO[1]}}
    a.cal, a.review, a.eng = Var("Default"), None, types.SimpleNamespace(still=None)
    assert "different microscope (Round one)" in a.cal_problem()


def test_the_names_belong_to_this_computer():
    assert "camera_names" in app.LOCAL_KEYS
