"""Tests for the helper functions of the app (microview/app.py) that need no window and no camera.

Author: David Libby
"""
import pytest

pytest.importorskip("cv2")
from microview import app  # noqa: E402  (must come after the check for OpenCV)


@pytest.mark.parametrize("text, value", [("5", 5.0), ("0.5", 0.5), ("1/8", 0.125), ("1 1/2", 1.5)])
def test_parse_length_reads_numbers_and_fractions(text, value):
    assert app.parse_length(text) == value


@pytest.mark.parametrize("text", ["abc", "0", "-2", ""])
def test_parse_length_refuses_text_that_is_not_a_length_above_zero(text):
    with pytest.raises(ValueError):
        app.parse_length(text)


def test_sizes_show_in_pixels_until_calibrated():
    assert app.fmt_len(100, None, "mm") == "100 px"
    assert app.fmt_len(100, 0.01, "mm") == "1 mm"
    assert app.fmt_len(100, 0.01, "in") == "0.03937 in"
    assert app.fmt_len(100, 0.01, "µm") == "1000 µm"


def test_distance_and_angle_marks():
    distance = app.primitives({"type": "Distance", "pts": [(0, 0), (30, 40)], "color": "#fff"}, 0.1, "mm")
    assert ("text", (15.0, 20.0), "5 mm") in distance
    angle = app.primitives({"type": "Angle", "pts": [(0, 10), (0, 0), (10, 0)], "color": "#fff"}, None, "mm")
    assert angle[-1] == ("text", (0, 0), "90.0°")


def test_safe_name_makes_a_part_name_fit_for_a_file_name():
    assert app.safe_name("part A/1: ok") == "part_A_1_ok"


def test_merge_settings_keeps_only_known_keys_of_the_right_type():
    cfg = {"unit": "mm", "burn": True, "adj": {"contrast": 1.0, "gamma": 1.0}, "folder": "here"}
    saved = {"unit": "in", "burn": "yes", "adj": {"contrast": 2.0, "unknown": 1}, "folder": "there", "extra": 1}
    app.merge_settings(cfg, saved, skip=("folder",))
    assert cfg == {"unit": "in", "burn": True, "adj": {"contrast": 2.0, "gamma": 1.0}, "folder": "here"}


def test_new_settings_put_captures_and_projects_in_the_user_folders(tmp_path, monkeypatch):
    from microview import paths
    monkeypatch.setattr(app, "SETTINGS_FILE", tmp_path / "settings.json")      # no settings yet
    cfg = app.App.load_settings(None)                      # the function does not use self
    assert cfg["folder"] == str(paths.default_captures())
    assert cfg["projects"] == str(paths.default_projects())
    assert paths.PROGRAM_DIR not in app.Path(cfg["folder"]).parents


def test_each_state_of_stitching_has_a_hint():
    # The window shows a hint for each state in which stitching continues. A state without a
    # hint would show the hint "Good", also when nothing is pasted.
    from microview import stitch
    states = (stitch.OK, stitch.ADDED, stitch.TOO_FAST, stitch.FOCUS, stitch.UNSURE, stitch.TURNED, stitch.HEIGHT,
              stitch.LOST)
    assert set(app.STITCH_HINTS) == set(states)
    for level, short, text in app.STITCH_HINTS.values():
        assert level in ("go", "wait", "stop") and short.endswith(".") and text.endswith(".")
        assert len(short) <= 40                      # it must fit above a small picture

