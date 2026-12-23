"""Tests for the file locations (microview/paths.py).

Each test points the standard data folder at a temporary folder, so the real settings of
the person who runs the tests are never read or changed.

Author: David Libby
"""
import json
import os
import sys

import pytest

from microview import paths


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A clean standard data folder in a temporary place, with no MICROVIEW_HOME."""
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    monkeypatch.setattr(paths, "default_data_dir", lambda: tmp_path / "standard")
    monkeypatch.setattr(paths, "OLD_SETTINGS", tmp_path / "program" / "microscope_settings.json")
    return tmp_path


def test_standard_data_folder_is_in_the_user_profile_not_the_program_folder(monkeypatch):
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    folder = paths.default_data_dir()
    assert folder.name == "MicroView"
    assert paths.PROGRAM_DIR not in folder.parents
    if os.name == "nt":
        assert folder.parent == type(folder)(os.environ["APPDATA"])
    elif sys.platform == "darwin":
        assert folder.parent.name == "Application Support"


def test_settings_and_log_are_in_the_data_folder(home):
    assert paths.settings_file() == home / "standard" / "settings.json"
    assert paths.log_file() == home / "standard" / "microview.log"


def test_environment_variable_overrules_the_data_folder(home, monkeypatch):
    monkeypatch.setenv(paths.ENV_HOME, str(home / "portable"))
    assert paths.data_dir() == home / "portable"
    assert paths.data_dir_fixed()


def test_move_copies_the_settings_and_leaves_a_pointer(home):
    (home / "standard").mkdir()
    (home / "standard" / "settings.json").write_text('{"unit": "in"}', "utf-8")
    paths.move_data_dir(home / "elsewhere")
    assert paths.data_dir() == home / "elsewhere"
    assert json.loads(paths.settings_file().read_text("utf-8")) == {"unit": "in"}
    paths.move_data_dir(home / "standard")                 # back to the standard folder: no pointer needed
    assert not (home / "standard" / paths.POINTER_NAME).exists()
    assert paths.data_dir() == home / "standard"


def test_move_does_not_replace_settings_that_are_already_there(home):
    (home / "standard").mkdir()
    (home / "standard" / "settings.json").write_text("old", "utf-8")
    (home / "elsewhere").mkdir()
    (home / "elsewhere" / "settings.json").write_text("kept", "utf-8")
    paths.move_data_dir(home / "elsewhere")
    assert paths.settings_file().read_text("utf-8") == "kept"


def test_a_pointer_to_a_missing_folder_is_ignored(home):
    (home / "standard").mkdir()
    (home / "standard" / paths.POINTER_NAME).write_text(json.dumps({"data": str(home / "gone")}), "utf-8")
    assert paths.data_dir() == home / "standard"
    (home / "standard" / paths.POINTER_NAME).write_text("not json", "utf-8")
    assert paths.data_dir() == home / "standard"


def test_migrate_copies_old_settings_once(home):
    old = paths.OLD_SETTINGS
    old.parent.mkdir()
    old.write_text('{"cal": "Metric"}', "utf-8")
    assert paths.migrate() is True
    assert json.loads(paths.settings_file().read_text("utf-8")) == {"cal": "Metric"}
    assert old.exists()                                    # copied, not moved
    paths.settings_file().write_text('{"cal": "New"}', "utf-8")
    assert paths.migrate() is False                        # never over settings that exist
    assert json.loads(paths.settings_file().read_text("utf-8")) == {"cal": "New"}


def test_migrate_without_old_settings_does_nothing(home):
    assert paths.migrate() is False
    assert not paths.settings_file().exists()


def test_default_capture_and_project_folders_are_in_the_users_own_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "user_folder", lambda name: tmp_path / name)
    assert paths.default_captures() == tmp_path / "Pictures" / "MicroView"
    assert paths.default_projects() == tmp_path / "Documents" / "MicroView"


def test_an_account_without_pictures_and_documents_gets_two_separate_folders(monkeypatch):
    monkeypatch.setattr(paths, "user_folder", lambda name: None)
    captures, projects = paths.default_captures(), paths.default_projects()
    assert captures != projects
    assert captures.parent == projects.parent == paths.Path.home() / "MicroView"


ONE = [(0, 0, 1920, 1080)]
TWO = [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)]


def test_a_window_on_a_screen_that_exists_keeps_its_place():
    assert paths.fit_geometry("1360x860+40+30", ONE) == "1360x860+40+30"
    assert paths.fit_geometry("1360x860+2200+100", TWO) == "1360x860+2200+100"


def test_a_window_on_a_monitor_that_is_gone_moves_to_the_main_screen():
    assert paths.fit_geometry("1360x860+2200+100", ONE) == "1360x860+280+73"
    assert paths.fit_geometry("1360x860+-1800+100", ONE) == "1360x860+280+73"      # the monitor was at the left
    assert paths.fit_geometry("1360x860+100+1500", ONE) == "1360x860+280+73"       # the monitor was below


def test_a_window_with_only_a_sliver_on_screen_moves_too():
    assert paths.fit_geometry("1360x860+1900+100", ONE) == "1360x860+280+73"       # 20 pixels are not enough to grab
    assert paths.fit_geometry("1360x860+1700+100", ONE) == "1360x860+1700+100"     # 220 pixels are


def test_a_window_larger_than_the_screen_is_made_smaller():
    assert paths.fit_geometry("3000x2000+5000+0", [(0, 0, 1280, 720)]) == "1280x680+0+13"


def test_a_size_without_position_and_damaged_text_go_to_the_main_screen():
    assert paths.fit_geometry("1360x860", ONE) == "1360x860+280+73"
    assert paths.fit_geometry("nonsense", ONE) == "1360x860+280+73"


def test_a_second_monitor_at_the_left_has_negative_positions():
    left = [(0, 0, 1920, 1080), (-1920, 0, 0, 1080)]
    assert paths.fit_geometry("1360x860+-1800+100", left) == "1360x860+-1800+100"
