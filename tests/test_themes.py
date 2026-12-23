"""Tests for the colour themes (microview/themes.py).

Author: David Libby
"""
import re

import pytest

from microview import themes


def luminance(colour):
    """The relative luminance of "#rrggbb", as the WCAG contrast formula defines it."""
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("name", list(themes.THEMES))
def test_each_theme_has_a_valid_colour_for_each_role(name):
    about, dark, values = themes.THEMES[name]
    assert about and isinstance(dark, bool)
    assert len(values) == len(themes.ROLES)
    assert all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in values)
    c = themes.colours(name)
    assert (luminance(c["PANEL"]) < 0.3) == dark           # "dark" must tell the truth: the title bar uses it


@pytest.mark.parametrize("name", list(themes.THEMES))
def test_text_can_be_read_in_each_theme(name):
    c = themes.colours(name)
    for text, back in (("FG", "PANEL"), ("FG", "BG"), ("FG", "FIELD"), ("FG", "BTN"), ("FG", "MENU"),
                       ("GO_TEXT", "GO"), ("DANGER_TEXT", "DANGER")):
        assert contrast(c[text], c[back]) >= 4.5, (name, text, back)
    for text, back in (("DIM", "PANEL"), ("ACC", "PANEL"), ("WARN", "PANEL")):
        assert contrast(c[text], c[back]) >= 3, (name, text, back)


def test_default_theme_is_the_original_look():
    c = themes.colours(themes.DEFAULT)
    assert (c["BG"], c["PANEL"], c["FG"], c["ACC"]) == ("#12171b", "#1c2329", "#dfe7ec", "#35c2a1")


def test_unknown_and_follow_names_resolve_to_a_real_theme(monkeypatch):
    assert themes.resolve("No such theme") == themes.DEFAULT
    monkeypatch.setattr(themes, "system_is_dark", lambda: True)
    assert themes.resolve(themes.FOLLOW) == "Dark"
    monkeypatch.setattr(themes, "system_is_dark", lambda: False)
    assert themes.resolve(themes.FOLLOW) == "Light"


def test_choices_start_with_the_default_and_list_each_theme_once():
    names = themes.choices()
    assert names[:2] == [themes.DEFAULT, themes.FOLLOW]
    assert sorted(names[2:] + [themes.DEFAULT]) == sorted(themes.THEMES)


def test_the_app_takes_the_colours_of_a_theme():
    pytest.importorskip("cv2")
    from microview import app
    try:
        app.use_theme("Sand")
        assert app.BG == themes.colours("Sand")["BG"]
        assert app.help_module.CARD == themes.colours("Sand")["PANEL"]
        assert app.GUIDE_COLOUR == "#35c2a1"               # drawn into saved pictures: never changes
    finally:
        app.use_theme(themes.DEFAULT)
