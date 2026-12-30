"""Tests for the controls inside the camera. A pretend driver takes the place of the camera.

Author: David Libby
"""
import os

import pytest

pytest.importorskip("cv2")
import numpy as np

from microview import app, controls  # (must come after the check for OpenCV)

ID = "vid_0ac8&pid_3420"


class Driver:
    """The two DirectShow interfaces of a camera, for ask() and call() of microview/controls.py.

    has  {name: [lowest, highest, step, default, flags the control can have, value, flags now]}
    """
    def __init__(self, **has):
        self.has = {controls.PROPERTIES[n]: v for n, v in has.items()}
        self.sets, self.refuse = [], False
        self.stuck = ()                   # numbers of the properties that take a value but do not change

    def ask(self, iid):
        return iid if any(i == iid for i, _ in self.has) else None

    def call(self, obj, slot, types, prop, *args):
        assert len(types) == len(args) + 1
        c = self.has.get((obj, prop))
        if c is None:
            return -1
        if slot == 3:
            for p, v in zip(args, c[:5]):
                p._obj.value = v
        elif slot == 5:
            args[0]._obj.value, args[1]._obj.value = c[5:]
        else:
            if self.refuse:
                return -1
            self.sets.append((prop, *args))
            if prop not in self.stuck:
                c[5:] = args
        return 0


def full():
    return Driver(exposure=[-11, -2, 1, -6, 3, -5, 1], gain=[0, 100, 4, 0, 2, 8, 2],
                  white=[2800, 6500, 100, 4600, 3, 5000, 1])


# ------------------------------------------------------------ the list of controls
def test_the_list_has_only_the_controls_of_the_camera():
    d = full()
    c = controls.read_all(d.ask, d.call)
    assert list(c) == ["exposure", "gain", "white"]
    assert c["exposure"] == dict(lo=-11, hi=-2, step=1, default=-6, can_auto=True, value=-5, auto=True)
    assert c["gain"]["can_auto"] is False and c["gain"]["auto"] is False


def test_a_camera_without_controls():
    d = Driver()
    assert controls.read_all(d.ask, d.call) == {}
    assert controls.write_all(d.ask, d.call, {"gain": (3, False)}) == [] and d.sets == []


@pytest.mark.parametrize("control", [
    [5, 5, 1, 5, 3, 5, 2],                        # only one value
    [0, 9, 1, 5, 1, 5, 1],                        # only automatic
])
def test_a_control_that_the_user_cannot_set_is_not_in_the_list(control):
    d = Driver(gain=control)
    assert controls.read_all(d.ask, d.call) == {}


def test_a_camera_number_that_does_not_exist_has_no_controls():
    assert controls.read(app.walk_cameras, 99) == {}
    assert controls.write(app.walk_cameras, 99, {"gain": (1, False)}) == ({}, [], [])


@pytest.mark.skipif(os.name == "nt", reason="Windows gives the list")
def test_other_systems_give_no_controls():
    assert controls.read(None, 0) == {}


# ------------------------------------------------------------ setting them
def test_values_fit_the_range_and_the_steps():
    d = full()
    wanted = {"gain": (47, False), "exposure": (-40, False), "white": (9999, False)}
    assert controls.write_all(d.ask, d.call, wanted) == []
    assert d.sets == [(9, 48, 2), (4, -11, 2), (7, 6500, 2)]


def test_automatic_off_keeps_the_value_in_use():
    d = full()
    controls.write_all(d.ask, d.call, {"exposure": (None, False)})
    assert d.sets == [(4, -5, 2)]


def test_automatic_is_not_used_when_the_camera_does_not_have_it():
    d = full()
    controls.write_all(d.ask, d.call, {"gain": (8, True), "white": (5000, True)})
    assert d.sets == [(9, 8, 2), (7, 5000, 1)]


def test_a_refused_change_is_reported():
    d = full()
    d.refuse = True
    assert controls.write_all(d.ask, d.call, {"gain": (8, False)}) == ["gain"]


@pytest.mark.parametrize("name, lo, hi, value, text", [
    ("exposure", -11, -2, -6, "-6"), ("white", 2800, 6500, 4600, "4600 K"),
    ("white", 0, 8192, 2656, "2656"),             # the scale of the H1612 microscope is not in kelvin
    ("gain", 1024, 16384, 1200, "1200")])
def test_the_text_of_a_value(name, lo, hi, value, text):
    assert controls.text(name, dict(lo=lo, hi=hi), value) == text


def test_bad_values_in_the_settings_are_ignored():
    entry = {"gain": [5, False], "white": [5], "focus": ["x", True], "zoom": [1, True], "exposure": [-5, 1]}
    assert controls.saved(entry) == {"gain": (5, False)}
    assert controls.saved(None) == controls.saved([1]) == {}


# ------------------------------------------------------------ the camera thread
def session(monkeypatch, driver, saved, frames=3, during=None, tested=None, picture=None):
    """Run one connection of the camera thread with a pretend camera and driver. Returns the Camera.

    tested   the results of the picture test that the app has already. The default says that
             each control of the pretend camera changes the picture, so there is no new test.
    picture  picture(driver) returns the grey level of the next frame. The default is 90.
    """
    cam = app.Camera("Test", "640x480")
    cam.saved_controls = saved
    cam.tested = {ID: []} if tested is None else tested
    monkeypatch.setattr(app, "list_cameras", lambda: [("Test", ID)])
    monkeypatch.setattr(app, "camera_sizes", lambda i: [])
    monkeypatch.setattr(controls, "with_camera", lambda walk, i, work: work(driver.ask, driver.call))
    monkeypatch.setattr(controls.os, "name", "nt")

    class Capture:
        n = 0

        def isOpened(self):
            return True

        def set(self, *a):
            pass

        def read(self):
            Capture.n += 1
            if Capture.n == 2 and during:
                during(cam)
            if Capture.n > 2 and not picture:   # the picture test reads many frames
                app.time.sleep(0.16)              # longer than the wait between two changes
            if Capture.n >= frames:
                cam.quit.set()
            return True, np.full((48, 64, 3), picture(driver) if picture else 90, np.uint8)

        def release(self):
            pass
    monkeypatch.setattr(app.cv2, "VideoCapture", lambda *a: Capture())
    cam._session()
    return cam


@pytest.fixture
def windows_only():
    if os.name != "nt":
        pytest.skip("camera controls are for Windows")


def test_the_saved_values_are_set_at_each_connection(monkeypatch, windows_only):
    d = full()
    cam = session(monkeypatch, d, {ID: {"gain": [12, False]}, "vid_1111&pid_2222": {"white": [3000, False]}})
    assert d.sets == [(9, 12, 2)]
    assert cam.controls["gain"]["value"] == 12


def test_a_change_reaches_the_camera_and_only_the_newest_value_counts(monkeypatch, windows_only):
    d = full()

    def move(cam):
        for v in (20, 40, 60):
            cam.set_controls({"gain": (v, False)})
    cam = session(monkeypatch, d, {}, during=move)
    assert d.sets == [(9, 60, 2)]
    assert cam.controls["gain"]["value"] == 60 and cam.refused == []


def test_a_control_that_the_camera_does_not_change_is_found(monkeypatch, windows_only):
    d = full()
    d.stuck = (9,)                                # the gain, like the H1612 microscope
    cam = session(monkeypatch, d, {}, during=lambda c: c.set_controls({"gain": (60, False), "white": (3000, False)}))
    assert cam.ignored == {"gain"} and cam.refused == []
    assert cam.controls["gain"]["value"] == 8 and cam.controls["white"]["value"] == 3000


def test_the_value_that_the_camera_has_already_is_not_ignored(monkeypatch, windows_only):
    d = full()
    d.stuck = (9,)
    cam = session(monkeypatch, d, {}, during=lambda c: c.set_controls({"gain": (8, False), "exposure": (None, False)}))
    assert cam.ignored == set()


def test_a_new_exposure_setting_gives_the_gain_a_new_chance(monkeypatch, windows_only):
    d = full()
    d.stuck = (9,)

    def during(cam):
        cam.ignored = {"gain"}
        cam.set_controls({"exposure": (-4, False)})        # it was automatic
    assert session(monkeypatch, d, {}, during=during).ignored == set()


def test_a_camera_without_controls_gives_a_picture(monkeypatch, windows_only):
    cam = session(monkeypatch, Driver(), {ID: {"gain": [12, False]}})
    assert cam.connected and cam.controls == {}


def test_a_driver_error_does_not_stop_the_picture(monkeypatch, windows_only):
    d = full()

    def broken(*a):
        raise OSError("driver")
    d.call = broken
    cam = session(monkeypatch, d, {})
    assert cam.connected and cam.controls == {}


def test_a_project_does_not_bring_its_controls():
    assert "controls" in app.LOCAL_KEYS and "no_effect" in app.LOCAL_KEYS


# ------------------------------------------------------------ the test with the picture
class Scene:
    """A pretend camera and its picture, for controls.without_effect().

    works   the controls that change the picture. The other ones take each value, but the
            picture stays the same: like the microscope with the USB id 349C:3601.
    level   the grey level of the picture when no control changes it.
    """
    def __init__(self, works=("exposure", "gain", "white"), level=120.0, moving=0.0):
        self.has = {"exposure": dict(lo=-11, hi=-2, step=1, default=-6, can_auto=True, value=-5, auto=True),
                    "gain": dict(lo=0, hi=255, step=1, default=128, can_auto=False, value=89, auto=False),
                    "white": dict(lo=0, hi=255, step=1, default=0, can_auto=True, value=29, auto=False)}
        self.now = {n: (c["value"], c["auto"]) for n, c in self.has.items()}
        self.works, self.level, self.moving, self.looks, self.changes = works, level, moving, 0, []

    def change(self, wanted):
        self.changes.append(dict(wanted))
        self.now.update(wanted)

    def look(self):
        self.looks += 1
        if self.level is None:
            return None
        blue = green = red = self.level + self.moving * self.looks
        if "exposure" in self.works:
            blue = green = red = blue + 8 * (self.now["exposure"][0] + 5)
        if "gain" in self.works:
            blue, green, red = (v + (self.now["gain"][0] - 89) / 4 for v in (blue, green, red))
        if "white" in self.works:
            blue, red = blue - (self.now["white"][0] - 29) / 10, red + (self.now["white"][0] - 29) / 10
        return [min(max(v, 0.0), 255.0) for v in (blue, green, red)]


def test_each_control_that_changes_the_picture_stays():
    s = Scene()
    assert controls.without_effect(s.has, s.change, s.look) == []


def test_a_control_that_does_not_change_the_picture_is_found():
    s = Scene(works=("exposure",))
    assert controls.without_effect(s.has, s.change, s.look) == ["gain", "white"]
    s = Scene(works=("white",))
    assert controls.without_effect(s.has, s.change, s.look) == ["exposure", "gain"]


def test_a_control_with_a_highest_value_that_the_camera_ignores_stays():
    """The microscope 0AC8:3420 takes its highest white balance, but keeps the picture that it had (#21)."""
    s, shown = Scene(), {"white": 29}

    def look():
        if s.now["white"][0] != s.has["white"]["hi"]:
            shown["white"] = s.now["white"][0]
        return [120.0 - shown["white"] / 10, 120.0, 120.0 + shown["white"] / 10]
    assert controls.without_effect({"white": s.has["white"]}, s.change, look) == []
    assert s.now["white"] == (29, False)


def test_the_test_puts_each_control_back():
    s = Scene(works=())
    controls.without_effect(s.has, s.change, s.look)
    assert s.now == {"exposure": (-5, True), "gain": (89, False), "white": (29, False)}
    # Each control went to its two ends.
    assert {"gain": (0, False)} in s.changes and {"gain": (255, False)} in s.changes


@pytest.mark.parametrize("scene", [Scene(works=(), level=5.0), Scene(works=(), level=250.0),
                                   Scene(works=(), level=None), Scene(works=(), moving=3.0)])
def test_no_result_when_the_picture_is_dark_white_missing_or_moving(scene):
    assert controls.without_effect(scene.has, scene.change, scene.look) is None
    assert scene.now == {"exposure": (-5, True), "gain": (89, False), "white": (29, False)}


def test_a_camera_without_these_controls_needs_no_picture():
    s = Scene()
    assert controls.without_effect({"focus": dict(lo=0, hi=10, value=5, auto=False)}, s.change, s.look) == []
    assert s.looks == 0 and s.changes == []


def gain_only(driver):
    """The picture of a pretend camera where only the gain has an effect: brighter with more gain."""
    return 60 + driver.has[controls.PROPERTIES["gain"]][5]


def test_the_camera_thread_hides_a_control_without_effect_and_remembers_it(monkeypatch, windows_only):
    tested = {}
    cam = session(monkeypatch, full(), {ID: {"white": [3000, False]}}, frames=200, tested=tested, picture=gain_only)
    assert cam.dead == ["exposure", "white"] and list(cam.controls) == ["gain"]
    assert tested == {ID: ["exposure", "white"]}
    # The saved value of a control without effect is not set.
    d = full()
    cam = session(monkeypatch, d, {ID: {"white": [3000, False], "gain": [12, False]}}, tested=tested, picture=gain_only)
    assert d.sets == [(9, 12, 2)] and list(cam.controls) == ["gain"]


def test_the_camera_thread_keeps_each_control_when_the_test_is_not_possible(monkeypatch, windows_only):
    tested = {}
    cam = session(monkeypatch, full(), {}, frames=200, tested=tested, picture=lambda d: 3)
    assert tested == {} and cam.dead == []


def test_a_change_does_not_bring_back_a_control_without_effect(monkeypatch, windows_only):
    cam = session(monkeypatch, full(), {}, tested={ID: ["white"]},
                  during=lambda c: c.set_controls({"gain": (60, False)}))
    assert list(cam.controls) == ["exposure", "gain"] and cam.controls["gain"]["value"] == 60


def test_test_again_tests_the_camera_again(monkeypatch, windows_only):
    tested = {ID: ["gain"]}

    def during(cam):
        tested.pop(ID)
        cam.test_again()
    cam = session(monkeypatch, full(), {}, frames=200, tested=tested, picture=gain_only, during=during)
    assert tested == {ID: ["exposure", "white"]} and list(cam.controls) == ["gain"]
