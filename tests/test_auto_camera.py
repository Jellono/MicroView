"""Tests for "Auto (microscope)": which camera it uses, and what the app remembers. No test needs a camera.

Author: David Libby
"""
import types

import pytest

pytest.importorskip("cv2")

from microview import app  # (must come after the check for OpenCV)

WEBCAM = ("Integrated Webcam", r"\\?\usb#vid_0bda&pid_5521&mi_00#6&1#{guid}\global")
KNOWN = ("HD video", r"\\?\USB#VID_349C&PID_3601&MI_00#7&2#{guid}\global")
OTHER = ("H1612 Camera", r"\\?\usb#vid_0ac8&pid_3420&mi_00#8&3#{guid}\global")
OTHER_ID = "vid_0ac8&pid_3420"
MAC = [(f"Camera {i}", "") for i in range(4)]


# ------------------------------------------------------------ the choice
@pytest.mark.parametrize("cams, remembered, index", [
    ([WEBCAM, KNOWN], "", 1),                     # the known model needs no memory
    ([WEBCAM, OTHER], OTHER_ID, 1),               # a microscope that the user selected before
    ([KNOWN, OTHER], OTHER_ID, 1),                # the remembered one comes first
    ([WEBCAM, KNOWN], OTHER_ID, 1),               # the remembered one is not connected
    ([WEBCAM, OTHER], "", None),                  # nothing is known: do not guess
    ([WEBCAM], OTHER_ID, None),                   # only a webcam: do not start it
    ([WEBCAM], "", None),
    ([], OTHER_ID, None),
    (MAC, "", None),                              # macOS: the first camera is usually the webcam
    (MAC, "Camera 2", 2),
])
def test_the_camera_that_auto_uses(cams, remembered, index):
    assert app.auto_camera(cams, remembered) == index


# ------------------------------------------------------------ the camera thread
def find(monkeypatch, cams, device=app.AUTO, microscope="", source=("", "")):
    monkeypatch.setattr(app, "list_cameras", lambda: cams)
    cam = app.Camera(device, "640x480", microscope)
    cam.source = source
    return cam, cam._find()


def test_the_app_asks_when_auto_knows_no_camera(monkeypatch):
    cam, i = find(monkeypatch, [WEBCAM, ("Camera", ""), OTHER])
    assert i is None
    assert cam.choices == ["Integrated Webcam", "H1612 Camera"]


def test_no_camera_is_opened_before_the_user_answers(monkeypatch):
    monkeypatch.setattr(app, "list_cameras", lambda: [WEBCAM])

    def opened(*a):
        raise AssertionError("the webcam was started")
    monkeypatch.setattr(app.cv2, "VideoCapture", opened)
    cam = app.Camera(app.AUTO, "640x480")
    cam._session()
    assert cam.choices == ["Integrated Webcam"]
    assert "Microscope not found" in cam.status


def test_no_question_when_auto_finds_the_microscope(monkeypatch):
    cam, i = find(monkeypatch, [WEBCAM, OTHER], microscope=OTHER_ID)
    assert (i, cam.choices, cam.found) == (1, [], (OTHER_ID, "H1612 Camera"))


@pytest.mark.parametrize("microscope, source", [
    (OTHER_ID, (OTHER_ID, "H1612 Camera")), ("", (app.MICROSCOPE_ID, "HD video"))])
def test_no_question_when_the_microscope_is_only_disconnected(monkeypatch, microscope, source):
    cam, i = find(monkeypatch, [WEBCAM], microscope=microscope, source=source)
    assert i is None and cam.choices == []


def test_a_camera_that_the_user_selected_by_name(monkeypatch):
    cam, i = find(monkeypatch, [KNOWN, WEBCAM], device="Integrated Webcam")
    assert i == 1 and cam.choices == []
    cam, i = find(monkeypatch, [KNOWN, WEBCAM], device="H1612 Camera")
    assert i is None and cam.choices == []


def test_no_question_without_a_camera(monkeypatch):
    cam, i = find(monkeypatch, [])
    assert i is None and cam.choices == []


# ------------------------------------------------------------ the memory
def window(device="H1612 Camera", chosen=None, connected=True, remembered=""):
    """The parts of the App that remember_camera() uses."""
    w = types.SimpleNamespace(
        cam=types.SimpleNamespace(source=(OTHER_ID, "H1612 Camera"), connected=connected, microscope=remembered),
        dev=types.SimpleNamespace(get=lambda: device), chosen=chosen or device,
        cfg={"microscope": remembered}, saved=0)

    def save():
        w.saved += 1
    w.save_settings = save
    return w


def test_a_selected_camera_with_a_picture_is_remembered_one_time():
    w = window()
    app.App.remember_camera(w)
    app.App.remember_camera(w)
    assert w.cfg["microscope"] == w.cam.microscope == OTHER_ID
    assert w.saved == 1


@pytest.mark.parametrize("change", [
    dict(connected=False),                        # it gave no picture
    dict(device="Integrated Webcam"),             # the new camera has no picture yet
    dict(device=app.AUTO),                        # the user selected no camera
    dict(chosen="HD video"),                      # the camera came with a project
])
def test_other_cameras_are_not_remembered(change):
    w = window(**change)
    app.App.remember_camera(w)
    assert w.cfg["microscope"] == "" and w.saved == 0


def test_a_project_does_not_bring_its_microscope():
    assert "microscope" in app.LOCAL_KEYS
