"""Shared set-up for the tests.

The tests import the microview package from the folder above this one, so they run
from a fresh clone without an install.

Author: David Libby
"""
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def no_real_camera(monkeypatch):
    """Keep each test away from the cameras of this computer.

    The camera thread reads the controls of the camera and tests them with the picture. With
    a real camera behind a pretend picture, a test would change the exposure of that camera.
    A test that needs controls puts its own pretend driver in this place.
    """
    try:
        from microview import controls
    except ImportError:                   # no OpenCV: the tests of the camera are skipped
        return
    monkeypatch.setattr(controls, "with_camera", lambda walk, index, work: None)


@pytest.fixture
def temp_home(tmp_path, monkeypatch):
    """Send the work folders of projects to a folder that pytest removes afterward."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    return tmp_path
