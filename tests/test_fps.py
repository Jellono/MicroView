"""Tests for the frame rate display. No test opens a window or a real camera.

Author: David Libby
"""
import pytest

pytest.importorskip("cv2")

from microview import app  # (must come after the check for OpenCV)


@pytest.mark.parametrize("connected, fps, age, text", [
    (True, 29.7, 0.03, "FPS  30"),
    (True, 0.0, 0.03, "FPS  …"),                  # the first measurement is not ready
    (True, 29.7, 1.5, "FPS  0"),                  # the frames stopped
    (False, 29.7, 0.03, "FPS  --"),               # no old value after the camera disconnects
])
def test_the_text_of_the_display(connected, fps, age, text):
    assert app.fps_text(connected, fps, age) == text


def test_a_new_connection_does_not_keep_the_old_rate(monkeypatch):
    cam = app.Camera("Test", "640x480")
    cam.fps = 30.0
    monkeypatch.setattr(app, "list_cameras", lambda: [("Test", "path")])
    monkeypatch.setattr(app, "camera_sizes", lambda i: [])

    class Closed:
        def isOpened(self):
            return False

        def release(self):
            pass
    monkeypatch.setattr(app.cv2, "VideoCapture", lambda *a: Closed())
    cam._session()
    assert cam.fps == 0
