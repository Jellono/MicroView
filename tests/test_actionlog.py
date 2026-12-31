"""Tests for the project log: the entries (microview/actionlog.py) and their place in the project file.

Author: David Libby
"""
import csv
import getpass
import os
import sqlite3
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from microview import actionlog
from microview.project import Project

ROOT = Path(__file__).resolve().parent.parent


# ---- the user
def test_the_user_name_comes_from_the_system_and_not_from_a_variable(monkeypatch):
    for name in ("LOGNAME", "USER", "LNAME", "USERNAME"):
        monkeypatch.setenv(name, "somebody else")
    name = actionlog.user_name()
    assert name and name not in ("somebody else", actionlog.UNKNOWN)


def test_linux_and_macos_ask_for_the_account_of_the_process(monkeypatch):
    account = types.SimpleNamespace(getpwuid=lambda uid: types.SimpleNamespace(pw_name=f"user{uid}"))
    monkeypatch.setitem(sys.modules, "pwd", account)
    monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)
    assert actionlog._posix_user() == "user501"


def test_a_system_without_an_answer_gives_the_variable_or_a_clear_text(monkeypatch):
    def nothing():
        raise KeyError("no account")
    for name in ("_windows_user", "_posix_user"):
        monkeypatch.setattr(actionlog, name, nothing)
    monkeypatch.setattr(getpass, "getuser", lambda: "from a variable")
    assert actionlog.user_name() == "from a variable"
    monkeypatch.setattr(getpass, "getuser", nothing)
    assert actionlog.user_name() == actionlog.UNKNOWN


# ---- entries
def test_an_entry_has_the_time_with_its_offset_and_one_line_of_detail():
    now = datetime(2026, 12, 31, 9, 30, tzinfo=timezone(timedelta(hours=-5)))
    when, user, action, detail = actionlog.entry("anna", "Note", "line one\n  line two", now)
    assert datetime.fromisoformat(when) == now
    assert (user, action, detail) == ("anna", "Note", "line one line two")
    assert len(actionlog.entry("anna", "Note", "x" * 9000)[3]) == actionlog.DETAIL_MAX
    assert actionlog.local_time("not a time") == "not a time"


def test_find_uses_the_text_and_the_user():
    log = [("t3", "Anna", "Snapshot saved", "b.png"), ("t2", "Ben", "Snapshot saved", "a.png"),
           ("t1", "Anna", "Project opened", "")]
    assert actionlog.find(log) == log
    assert actionlog.find(log, "SNAPSHOT") == log[:2]
    assert actionlog.find(log, "snapshot", "Anna") == log[:1]
    assert actionlog.find(log, user="Ann") == []


def test_the_export_has_the_oldest_first_and_no_formula(tmp_path):
    log = [("2", "ben", "Files added", "=1+1"), ("1", "anna", "Project opened", "é")]
    actionlog.write_csv(tmp_path / "log.csv", log)
    with open(tmp_path / "log.csv", newline="", encoding="utf-8-sig") as fh:
        assert list(csv.reader(fh)) == [list(actionlog.COLUMNS), ["1", "anna", "Project opened", "é"],
                                        ["2", "ben", "Files added", "'=1+1"]]


# ---- changed settings
def test_changed_settings_show_the_old_and_the_new_value():
    old = {"adj": {"contrast": 1.0, "wb": [1.0, 1.0, 1.0]}, "show": {"grid": False}, "unit": "mm", "orient": [0, False]}
    new = {"adj": {"contrast": 1.4, "wb": [1.1, 1.0, 0.9]}, "show": {"grid": True}, "unit": "in", "orient": [1, True]}
    assert actionlog.changes(old, old) == []
    assert actionlog.changes(old, new) == [
        ("Picture adjusted", "Contrast: 1 → 1.4"), ("Picture adjusted", "White balance: 1 / 1 / 1 → 1.1 / 1 / 0.9"),
        ("Setting changed", "Grid: off → on"), ("Setting changed", "Unit: mm → in"),
        ("Setting changed", "Rotation: 0° → 90°, mirrored")]


def test_calibrations_and_camera_controls_have_their_own_actions():
    one, two = {"mm_per_px": 0.005}, {"mm_per_px": 0.01}
    assert actionlog.changes({"cals": {"A": one, "B": one}}, {"cals": {"A": two, "C": one}}) == [
        ("Calibration changed", "A: 0.01 mm per pixel"), ("Calibration removed", "B"),
        ("Calibration saved", "C: 0.005 mm per pixel")]
    assert actionlog.changes({"controls": {}}, {"controls": {"cam": {"gain": [20, False], "white": [5, True]}}}) == [
        ("Camera control changed", "Gain: 20"), ("Camera control changed", "White balance: automatic")]
    assert actionlog.changes({"controls": {"cam": {"gain": [20, False]}}}, {"controls": {}}) == [
        ("Camera control changed", "All controls: default values")]


def test_wrong_types_in_the_settings_of_a_project_do_not_stop_the_log():
    odd = {"adj": 5, "show": None, "cals": {"A": 3}, "controls": {"cam": "x"}, "camera_names": {"cam": 1},
           "orient": "x"}
    assert actionlog.changes({}, odd) and actionlog.changes(odd, {})


# ---- the project file
def test_the_log_survives_a_reopen_and_goes_with_a_copy(temp_home):
    p = Project(temp_home / "job.mvproj", create=True)
    first, second = actionlog.entry("anna", "Project created"), actionlog.entry("ben", "Snapshot saved", "a.png")
    p.add_log(first)
    p.add_log(second)
    p.backup(temp_home / "copy.mvproj")
    p.close()
    for name in ("job.mvproj", "copy.mvproj"):
        p = Project(temp_home / name)
        assert p.log() == [second, first]                     # the newest first
        p.close()


def test_a_project_of_an_older_version_gets_a_log(temp_home):
    Project(temp_home / "old.mvproj", create=True).close()    # a new project has no table before its first entry
    p = Project(temp_home / "old.mvproj")
    assert p.log() == []
    p.add_log(actionlog.entry("anna", "Project opened"))
    assert [e[1:3] for e in p.log()] == [("anna", "Project opened")]
    p.close()


def test_the_sample_project_has_no_log():
    """The repository is public. The log of the sample would show the user name of the maintainer."""
    db = sqlite3.connect(f"{(ROOT / 'Sample Project' / 'Sample Project.mvproj').as_uri()}?mode=ro", uri=True)
    try:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name = 'log'").fetchone() is None
    finally:
        db.close()


# ---- the app
class Window:
    """The parts of App that the log needs, without a window. The file work runs at once."""

    def __init__(self, project):
        self.project, self.user, self.said, self.discard = project, "anna", [], False
        self.log_failed = self.log_new = False
        self.log_seen = self.log_last = {"adj": {"contrast": 1.0}}
        self.log_t, self.contrast = 0.0, 1.0
        self.io = types.SimpleNamespace(submit=lambda work, *a: work(*a))
        self.uiq = types.SimpleNamespace(put=lambda f: f())

    def say(self, text, *a):
        self.said.append(text)

    def log_state(self):
        return {"adj": {"contrast": self.contrast}}


@pytest.fixture
def window(temp_home):
    """A Window with an open project."""
    app = pytest.importorskip("microview.app")
    for name in ("record", "write_log", "log_settings", "log_close"):
        setattr(Window, name, getattr(app.App, name))
    w = Window(Project(temp_home / "job.mvproj", create=True))
    yield w
    w.project = None


def test_the_app_writes_an_action_with_the_user(window):
    window.record("Mark added", "Distance: 2 mm")
    assert [e[1:] for e in window.project.log()] == [("anna", "Mark added", "Distance: 2 mm")] and window.log_new
    window.project.close()


def test_without_a_project_there_is_no_entry(window):
    proj, window.project = window.project, None
    window.record("Mark added")
    window.write_log(None, "Snapshot saved")
    window.log_settings(now=True)
    assert proj.log() == [] and window.said == []
    proj.close()


def test_a_slider_gives_one_entry_after_it_stops(window):
    for window.contrast in (1.1, 1.2, 1.4, 1.4, 1.4):         # five looks, one second after each other
        window.log_t = 0.0
        window.log_settings()
    assert [e[2:] for e in window.project.log()] == [("Picture adjusted", "Contrast: 1 → 1.4")]
    window.contrast = 2.0
    window.log_settings()                                     # less than a second later: too early
    assert len(window.project.log()) == 1
    window.log_close()                                        # but the end of the project does not wait
    assert [e[2:] for e in window.project.log()][:2] == [("Project closed", ""),
                                                         ("Picture adjusted", "Contrast: 1.4 → 2")]
    window.project.close()


def test_a_log_that_cannot_be_written_does_not_stop_the_work(window):
    window.project.close()                                    # each write fails from here on
    window.record("Mark added")
    window.record("Mark added")
    assert len(window.said) == 1 and "log" in window.said[0]
