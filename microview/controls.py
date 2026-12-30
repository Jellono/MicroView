"""The controls inside the camera: exposure, gain, white balance and focus.

The sliders of the Image tab change the picture after the capture. They cannot bring back
detail in an area that is fully white or fully black. The controls here change the capture.

Each camera model has its own set of controls, and many microscopes have only some of them.
So the app asks the driver which controls the camera has, and shows only these. Windows only:
on Linux and macOS read() returns no controls.

DirectShow has two interfaces for this. Both have the same three methods at the same places:
    slot 3  GetRange(property, *lowest, *highest, *step, *default, *flags)
    slot 4  Set(property, value, flags)
    slot 5  Get(property, *value, *flags)
The flag 1 means that the camera sets the value itself (automatic), 2 means a fixed value.
walk_cameras() in app.py explains how the app calls COM.

A control is a dict with the keys lo, hi, step, default, can_auto, value and auto.

Some cameras list a control, take each value and give it back, but do not change the picture.
The driver cannot tell. So without_effect() sets each control to some of its values and looks at
the picture.

Author: David Libby
"""
import ctypes
import os

AUTO_FLAG, MANUAL_FLAG = 1, 2
CAMERA = "C6E13370-30AC-11D0-A18C-00A0C9118956"        # IAMCameraControl
PICTURE = "C6E13360-30AC-11D0-A18C-00A0C9118956"       # IAMVideoProcAmp
# The controls that the app offers, in the order of the window: the interface, and the number
# of the property in it.
PROPERTIES = {"exposure": (CAMERA, 4), "gain": (PICTURE, 9), "white": (PICTURE, 7), "focus": (CAMERA, 6)}
LABELS = {"exposure": "Exposure", "gain": "Gain", "white": "White balance", "focus": "Focus"}
# The controls that without_effect() tests. The focus is not in it: on a flat part a change of
# the focus does not change the brightness or the colour.
TESTED = ("exposure", "gain", "white")
EFFECT_MIN = 2.0      # a control has an effect when a colour of the picture changes by this many grey levels
STEADY_MAX = 1.0      # the picture is steady when two looks differ by less than this
DARK, BRIGHT = 20.0, 235.0    # outside these limits the picture cannot show an effect


def with_camera(walk, index, work):
    """Run work(ask, call) for camera number index. Returns its result, or None when there is no such camera.

    walk             walk_cameras() of app.py.
    ask(guid text)   returns that interface of the camera, or None when the camera does not have it.
    call(...)        calls a method, as walk_cameras() describes.
    The camera can be in use by this program at the same time.
    """
    P, ref = ctypes.c_void_p, ctypes.byref

    def visit(i, mon, call, guid):
        """walk calls this for each camera. Do the work for the camera with the number index only."""
        if i != index:
            return None
        cam, open_ = P(), {}
        # Slot 8 of the moniker is BindToObject. It gives the camera as an IBaseFilter.
        if call(mon, 8, (P, P, P, P), None, None, ref(guid("56A86895-0AD4-11CE-B03A-0020AF0BA770")), ref(cam)) != 0:
            return None

        def ask(iid):
            """Return the interface iid of the camera, or None. Each one is asked for one time only."""
            if iid not in open_:
                out = P()
                call(cam, 0, (P, P), ref(guid(iid)), ref(out))
                open_[iid] = out
            return open_[iid] or None
        try:
            return work(ask, call)
        finally:
            for o in (*open_.values(), cam):
                if o:
                    call(o, 2, ())
    return next((r for r in walk(visit) if r is not None), None)


def read_all(ask, call):
    """Return {name: control} for each control of PROPERTIES that the camera has and that the user can set."""
    L, P = ctypes.c_long, ctypes.c_void_p
    found = {}
    for name, (iid, prop) in PROPERTIES.items():
        obj = ask(iid)
        if not obj:
            continue
        lo, hi, step, default, can, value, flags = (L() for _ in range(7))
        if call(obj, 3, (L, P, P, P, P, P), prop, *map(ctypes.byref, (lo, hi, step, default, can))) != 0:
            continue
        # A control that can only be automatic, or that has one value, gives the user nothing to set.
        if hi.value <= lo.value or not can.value & MANUAL_FLAG:
            continue
        if call(obj, 5, (L, P, P), prop, ctypes.byref(value), ctypes.byref(flags)) != 0:
            value, flags = default, L(MANUAL_FLAG)
        found[name] = dict(lo=lo.value, hi=hi.value, step=max(1, step.value), default=default.value,
                           can_auto=bool(can.value & AUTO_FLAG), value=value.value,
                           auto=bool(flags.value & AUTO_FLAG))
    return found


def write_all(ask, call, wanted):
    """Set controls. Returns the names of the controls that the camera refused.

    wanted  {name: (value, auto)}. A value of None means the value that the camera uses now.
            So the picture does not jump when the user turns the automatic setting off.
    Names that the camera does not have are ignored: they can come from the settings file.
    """
    L, has, refused = ctypes.c_long, read_all(ask, call), []
    for name, (value, auto) in wanted.items():
        c = has.get(name)
        if c is None:
            continue
        auto = bool(auto) and c["can_auto"]
        value = fit(c, c["value"] if value is None else value)
        iid, prop = PROPERTIES[name]
        if call(ask(iid), 4, (L, L, L), prop, value, AUTO_FLAG if auto else MANUAL_FLAG) != 0:
            refused.append(name)
    return refused


def read(walk, index):
    """Return the controls of camera number index as {name: control}. Empty when it has none."""
    if os.name != "nt":
        return {}
    return with_camera(walk, index, read_all) or {}


def write(walk, index, wanted):
    """Set the controls of camera number index, see write_all().

    Returns (controls as they are now, refused names, ignored names). Some cameras answer that
    a change is good, but keep the old value. These controls are "ignored".
    """
    if os.name != "nt":
        return {}, [], []

    def work(ask, call):
        """Read the controls, set the wanted values, and read again to see which ones the camera ignored."""
        before = read_all(ask, call)
        refused = write_all(ask, call, wanted)
        now = read_all(ask, call)
        ignored = [n for n, (value, auto) in wanted.items()
                   if n in now and n in before and n not in refused and value is not None and not now[n]["auto"]
                   and now[n]["value"] == before[n]["value"] != fit(before[n], value)]
        return now, refused, ignored
    return with_camera(walk, index, work) or ({}, [], [])


def without_effect(has, change, look):
    """Return the names of the controls in "has" that do not change the picture, or None when the test was not possible.

    has           the controls of the camera, as read() gives them.
    change(dict)  sets controls, as "wanted" of write_all().
    look()        returns the mean blue, green and red of the picture after the camera had time
                  for the last change, or None when there is no picture.

    The test sets each control to its lowest and to its highest value and compares the
    pictures. When they are equal, it also tries two values inside the range, see _samples().
    It is not possible when the picture is almost black or white, or when it moves:
    then the caller tries again at the next connection. At the end each control has the value
    and the automatic setting that it had at the start.
    """
    names = [n for n in TESTED if n in has]
    if not names:
        return []
    start = {n: (has[n]["value"], has[n]["auto"]) for n in names}
    dead = []
    try:
        # An automatic exposure makes the picture darker when the gain makes it brighter. So
        # hold each control at its value during the test.
        change({n: (v, False) for n, (v, _) in start.items()})
        first, second = look(), look()
        if first is None or second is None or not DARK < sum(first) / 3 < BRIGHT:
            return None
        if max(abs(a - b) for a, b in zip(first, second)) > STEADY_MAX:
            return None
        for n in names:
            looks = []
            for v in _samples(has[n]):
                change({n: (v, False)})
                got = look()
                if got is None:
                    return None
                looks.append(got)
                if _spread(looks) >= EFFECT_MIN:
                    break                 # the control works, more values tell nothing new
            else:
                dead.append(n)
            change({n: (start[n][0], False)})
        return dead
    finally:
        change(start)


def _samples(c):
    """Return the values of the control c that the test uses: the two ends, then two values between them.

    The ends come first, because they show most effects at once. They are not sufficient: the
    microscope 0AC8:3420 has a white balance from 0 to 8192, but it ignores 8192 and keeps
    the picture that it had. So the two ends look equal, and 8191 is very different.
    """
    third = (c["hi"] - c["lo"]) / 3
    return list(dict.fromkeys(fit(c, v) for v in (c["lo"], c["hi"], c["lo"] + third, c["hi"] - third)))


def _spread(looks):
    """Return the largest difference of one colour between the pictures in looks, in grey levels."""
    return max(max(one) - min(one) for one in zip(*looks))


def fit(c, value):
    """Return the nearest value to "value" that the control c can have."""
    steps = round((min(max(value, c["lo"]), c["hi"]) - c["lo"]) / c["step"])
    return min(c["lo"] + steps * c["step"], c["hi"])


def text(name, c, value):
    """Return a value of the control c for the user.

    The exposure has no unit. In theory the number is a power of two of a second, but a real
    microscope gave 30 pictures per second at the number for "4 seconds". The white balance
    is in kelvin only when the range can be a colour temperature: the same microscope has a
    range from 0 to 8192.
    """
    return f"{value} K" if name == "white" and c["lo"] >= 1000 and c["hi"] <= 20000 else str(value)


def saved(entry):
    """Return the saved controls of one camera as {name: (value, auto)}, without anything that is not valid.

    The settings file can be edited by hand, so nothing in it is trusted.
    """
    out = {}
    for name, v in list(entry.items()) if isinstance(entry, dict) else ():
        if name in PROPERTIES and isinstance(v, list) and len(v) == 2 and type(v[0]) is int and type(v[1]) is bool:
            out[name] = tuple(v)
    return out
