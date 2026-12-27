"""Tests for the connection between a calibration and the microscope that made it.

No test opens a window or a real camera.

Author: David Libby
"""
import types

import pytest

pytest.importorskip("cv2")
import numpy as np

from microview import app  # (must come after the check for OpenCV)

ONE, TWO = ("vid_349c&pid_3601", "First"), ("vid_0ac8&pid_3420", "Second")
OLD = {"mm_per_px": 0.006, "res": "64x48"}
NEW = {**OLD, "camera": ONE[0], "camera_name": ONE[1], "note": "low zoom"}


class Var:
    """Stands in for a Tk variable."""
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def window(cals, chosen="Default", ident=ONE, frame=(48, 64)):
    """An App without a window: only the parts that the calibration functions use."""
    a = app.App.__new__(app.App)
    a.cfg, a.cal, a.unit, a.res = {"cals": cals}, Var(chosen), Var("mm"), Var("64x48")
    a.cam = types.SimpleNamespace(source=ident, frame=np.zeros((*frame, 3), np.uint8) if ident[0] else None)
    a.eng = types.SimpleNamespace(still=None)
    a.review = a.review_mmpp = a.root = None
    a.frozen_ident, a.said, a.saved = ("", ""), [], 0
    a.cal_box = types.SimpleNamespace(config=lambda **k: None)
    a.say = lambda text, *r, **k: a.said.append(text)
    a.sync_cfg = a.mark_dirty = lambda: None
    a.save_settings = lambda: setattr(a, "saved", a.saved + 1)
    return a


def answers(monkeypatch, *texts, yes=True):
    """Give these answers to the text questions, and one answer to all yes/no questions. Returns what was asked."""
    asked, texts = [], list(texts)

    def text(title, question, initialvalue="", parent=None):
        asked.append((question, initialvalue))
        return texts.pop(0)

    def yes_no(title, question):
        asked.append((question, None))
        return yes
    monkeypatch.setattr(app.simpledialog, "askstring", text)
    monkeypatch.setattr(app.messagebox, "askyesno", yes_no)
    return asked


@pytest.mark.parametrize("name, path, result", [
    ("HD video", r"\\?\usb#vid_349c&pid_3601&mi_00#7&1a2b&0&0000#{65e8773d}\global", ONE[0]),
    ("HD video", r"\\?\USB#VID_349C&PID_3601&MI_00#9&ffff&0&0000#{65e8773d}\global", ONE[0]),   # another port
    ("H (0)", "vid_0ac8&pid_3420", TWO[0]),                                                     # Linux
    ("Camera 1", "", "Camera 1"),                                                               # macOS
])
def test_camera_id(name, path, result):
    assert app.camera_id(name, path) == result


@pytest.mark.parametrize("cal, ident, frame, state", [
    (NEW, ONE, (48, 64), "ok"),
    (NEW, TWO, (48, 64), "camera"),               # the same resolution, a different microscope
    (NEW, ONE, (24, 32), "size"),
    (NEW, TWO, (24, 32), "camera"),
    (OLD, ONE, (48, 64), "unknown"),              # from version 1.5.0
    (NEW, ("", ""), (48, 64), "ok"),              # no camera yet: no false warning
])
def test_a_calibration_is_used_only_with_its_own_camera(cal, ident, frame, state):
    a = window({"Default": cal}, ident=ident, frame=frame)
    assert a.cal_state() == state
    assert a.mmpp() == (0.006 if state == "ok" else None)
    assert bool(a.cal_problem()) == (state != "ok")


def test_no_calibration_is_not_a_problem():
    a = window({}, chosen="")
    assert a.cal_state() == "" and a.mmpp() is None and a.cal_problem() == ""


def test_the_warning_names_both_microscopes():
    text = window({"Default": NEW}, ident=TWO).cal_problem()
    assert "First" in text and "Second" in text


def test_a_frozen_frame_keeps_its_camera():
    a = window({"Default": NEW})
    a.eng.still, a.frozen_ident, a.cam.source = np.zeros((48, 64, 3), np.uint8), ONE, TWO
    assert a.mmpp() == 0.006
    a.eng.still = None
    assert a.mmpp() is None


def test_an_opened_picture_keeps_its_own_scale():
    a = window({"Default": NEW}, ident=TWO)
    a.review, a.review_mmpp = "part.png", 0.02
    assert a.mmpp() == 0.02


def test_a_new_calibration_saves_the_camera_and_the_note(monkeypatch):
    a = window({}, chosen="")
    asked = answers(monkeypatch, "5", "Bench", " high zoom ")
    a.finish_cal(1000)
    assert a.cfg["cals"]["Bench"] == {"mm_per_px": 0.005, "res": "64x48", "camera": ONE[0],
                                      "camera_name": ONE[1], "note": "high zoom"}
    assert asked[1][1] == "Default" and a.mmpp() == 0.005


def test_cancel_of_the_note_still_saves_the_calibration(monkeypatch):
    a = window({}, chosen="")
    answers(monkeypatch, "5", "Bench", None)
    a.finish_cal(1000)
    assert a.cfg["cals"]["Bench"]["note"] == ""


@pytest.mark.parametrize("old", [OLD, NEW])
def test_the_calibration_of_another_microscope_is_not_replaced_without_a_question(monkeypatch, old):
    a = window({"Default": old}, ident=TWO)
    asked = answers(monkeypatch, "5", "Default", yes=False)
    a.finish_cal(1000)
    assert asked[1][1] == "Second"                # it offers a free name first
    assert a.cfg["cals"] == {"Default": old} and a.saved == 0


def test_an_old_calibration_works_after_the_user_confirms(monkeypatch):
    a = window({"Default": OLD})
    answers(monkeypatch, yes=True)
    a.adopt_cal()
    assert a.mmpp() == 0.006 and a.saved == 1
    a.cam.source = TWO
    assert a.mmpp() is None


def test_an_old_calibration_stays_unused_after_no(monkeypatch):
    a = window({"Default": OLD})
    answers(monkeypatch, yes=False)
    a.adopt_cal()
    assert a.cfg["cals"] == {"Default": OLD} and a.mmpp() is None and a.saved == 0


def test_the_calibration_of_another_microscope_cannot_be_connected(monkeypatch):
    a = window({"Default": NEW}, ident=TWO)
    asked = answers(monkeypatch)
    a.adopt_cal()
    assert not asked and a.cfg["cals"] == {"Default": NEW} and "different microscope" in a.said[0]


def test_old_settings_open_without_loss():
    cfg = {"cals": {}, "cal": ""}
    app.merge_settings(cfg, {"cals": {"Default": OLD}, "cal": "Default"})
    assert cfg == {"cals": {"Default": OLD}, "cal": "Default"}


def test_the_identity_changes_together_with_the_first_frame(monkeypatch):
    cam = app.Camera("Second", "64x48")
    cam.source = ONE                               # the last frame came from the first camera
    monkeypatch.setattr(app, "list_cameras", lambda: [("First", "vid_349c&pid_3601"), ("Second", "vid_0ac8&pid_3420")])
    monkeypatch.setattr(app, "camera_sizes", lambda i: [])
    seen = []

    class Capture:
        def isOpened(self):
            return True

        def set(self, *a):
            pass

        def read(self):
            seen.append(cam.source)
            cam.quit.set()
            return True, np.full((48, 64, 3), 90, np.uint8)

        def release(self):
            pass
    monkeypatch.setattr(app.cv2, "VideoCapture", lambda *a: Capture())
    cam._session()
    assert seen == [ONE] and cam.source == TWO
