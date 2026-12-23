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


@pytest.fixture
def temp_home(tmp_path, monkeypatch):
    """Send the work folders of projects to a folder that pytest removes afterward."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    return tmp_path
