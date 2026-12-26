"""Tests for the picture sizes of a camera: the list, the choice of a size, and the camera thread.

No test opens a real camera.

Author: David Libby
"""
import os

import pytest

pytest.importorskip("cv2")
import numpy as np

from microview import app  # (must come after the check for OpenCV)

ALL = ["3840x2160", "2560x1440", "1920x1080", "640x480"]


@pytest.mark.parametrize("wanted, sizes, used", [
    ("1920x1080", ALL, "1920x1080"),              # the camera has it
    ("1600x1200", ALL, "640x480"),                # the nearest smaller one: 1920x1080 has more pixels
    ("3000x2000", ALL, "2560x1440"),
    ("320x240", ALL, "640x480"),                  # all are larger: the smallest
    ("1920x1080", [], "1920x1080"),               # the sizes are not known
])
def test_best_size(wanted, sizes, used):
    assert app.best_size(wanted, sizes) == used


def test_a_camera_number_that_does_not_exist_has_no_sizes():
    assert app.camera_sizes(99) == []


@pytest.mark.skipif(os.name == "nt", reason="Windows gives the list")
def test_other_systems_give_no_list():
    assert app.camera_sizes(0) == []


class FakeCapture:
    """Stands in for cv2.VideoCapture. Gives the size it was asked for, then ends the session."""
    def __init__(self, cam):
        self.cam, self.asked = cam, {}

    def isOpened(self):
        return True

    def set(self, prop, value):
        self.asked[prop] = value

    def read(self):
        self.cam.quit.set()
        w, h = (int(self.asked[p]) for p in (app.cv2.CAP_PROP_FRAME_WIDTH, app.cv2.CAP_PROP_FRAME_HEIGHT))
        return True, np.full((h, w, 3), 90, np.uint8)

    def release(self):
        pass


def session(monkeypatch, wanted, sizes):
    """Run one connection of the camera thread with a pretend camera, and return the Camera."""
    cam = app.Camera("Test", wanted)
    monkeypatch.setattr(app, "list_cameras", lambda: [("Test", "path")])
    monkeypatch.setattr(app, "camera_sizes", sizes)
    monkeypatch.setattr(app.cv2, "VideoCapture", lambda *a: FakeCapture(cam))
    cam._session()
    return cam


def test_the_camera_offers_its_sizes_and_uses_the_wanted_one(monkeypatch):
    cam = session(monkeypatch, "3840x2160", lambda i: ALL)
    assert cam.sizes == ALL and cam.using == "3840x2160"
    assert cam.frame.shape == (2160, 3840, 3)


def test_a_size_that_the_camera_does_not_have_is_replaced_but_not_forgotten(monkeypatch):
    cam = session(monkeypatch, "3000x2000", lambda i: ALL)
    assert cam.using == "2560x1440" and cam.res == "3000x2000"
    assert cam.frame.shape == (1440, 2560, 3)


def test_an_error_in_the_size_list_does_not_stop_the_picture(monkeypatch):
    def broken(i):
        raise OSError("driver")
    cam = session(monkeypatch, "1280x720", broken)
    assert cam.sizes == [] and cam.connected and cam.frame.shape == (720, 1280, 3)


def test_a_new_choice_clears_the_size_in_use(monkeypatch):
    cam = session(monkeypatch, "3840x2160", lambda i: ALL)
    cam.configure("Test", "640x480")
    assert cam.using is None and cam.res == "640x480"
