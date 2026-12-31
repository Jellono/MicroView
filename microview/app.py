"""Micro View - live viewer, measuring and inspection tool for a USB microscope.

Needs: python -m pip install opencv-python-headless numpy pillow
Put the microscope in "PC Camera" mode.
The microscope ignores the standard brightness/contrast/gain camera controls,
so every image adjustment here is done in software.

How this file fits with the other files
    microview/app.py             this file: the app itself. Start it to run Micro View.
    microview/help.py         tooltips with moving pictures, the guided tour and the Help menu.
                               It gets this module's functions through the "core" object.
    microview/calibration.py  writes the printable calibration grids (PDF).
    microview/project.py      the project file (*.mvproj), a SQLite file with settings and captures.
    microview/actionlog.py    the log of the user actions in a project: the user name and the entries.
    microview/update.py       asks GitHub for a newer version and updates this copy of the app.

Main parts, in order
    1. Constants        file locations, the camera id, units, default adjustments.
    2. list_cameras     asks Windows (DirectShow) for the cameras, in the order OpenCV numbers them.
    3. Image functions  orient, adjust, compare, focus_score, white_balance, focus_stack.
    4. Measuring        lengths and areas, and the shapes of marks and guides (primitives, guides,
                        render_overlay, burn). The screen and the saved files use the same shapes.
    5. Files            save_image, load_image, merge_settings, safe_name.
    6. Worker threads   Camera reads frames. Engine makes the shown picture and records video.
    7. App              the window: layout, tools, capture, inspection, projects, compare.
    8. ProjectFiles     the window that lists the files of the open project.
       ProjectLog       the window that lists the actions of the users in the open project.
    9. main             logging, the Tk root window and the start of App.

Threads
    UI thread         runs Tk and all of App and ProjectFiles. Only this thread touches widgets.
    Camera thread     class Camera. It owns the capture device and publishes the newest frame.
    Engine thread     class Engine. It turns the newest frame into the picture on screen.
    File-work thread  App.io, a pool with one thread. It saves pictures, builds videos and reads
                      and writes the project file, one job after the other.
    The threads share data without locks where one side only replaces a whole object (a frame,
    the adjustments dict) and the other side only reads it. Worker threads never call Tk. They
    put a function in App.uiq, and App.tick runs it on the UI thread.

Coordinates
    Marks are stored in image pixels of the picture as shown (after rotate and mirror).
    App.to_img and App.to_cv convert between image pixels and canvas (screen) pixels.
    OpenCV pictures are numpy arrays in BGR order with shape (height, width, 3).

Author: David Libby
"""
import copy
import csv
import ctypes
import functools
import html
import io
import json
import logging
import logging.handlers
import math
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import types
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont, ImageTk
    from PIL.PngImagePlugin import PngInfo
except ImportError as e:                  # a .pyw has no console, so say it in a window
    _root = tk.Tk()
    _root.withdraw()
    messagebox.showerror("Micro View", f"A needed Python package is missing ({e.name}).\n\n"
                         "Open a terminal, run this, then start Micro View again:\n\n"
                         "python -m pip install opencv-python-headless numpy pillow")
    sys.exit(1)

from . import __version__, actionlog, align, analysis, calibration, controls, paths, themes
from . import help as help_module
from . import single
from . import stitch as stitch_module
from . import update as update_module
from . import watch, websearch
from .help import Help
from .stitch import Stitcher
from .pictures import open_picture
from .project import EXT as PROJECT_EXT, Project, ProjectError, fmt_size, kind_of

# The settings file and the log file are in the data folder of the user, never in the program
# folder (see microview/paths.py). main() sets both names again after it has moved old settings.
SETTINGS_FILE = paths.settings_file()
ICON = Path(__file__).resolve().parent / "icon.ico"      # the app icon; icon.png lies next to it
LOG_FILE = paths.log_file()
# The USB vendor and product id of the microscope that "Auto" knows without help. Windows puts
# them in the device path of the camera. All other models: see auto_camera().
MICROSCOPE_ID = "vid_349c&pid_3601"
# The number of frames that a camera gets to use a new value of a control, see Camera._usable().
CONTROL_SETTLE = 8
AUTO = "Auto (microscope)"
CAMERA_NAME_MAX = 40                      # longer names do not fit in the camera list
# The sizes to offer when the camera does not tell which sizes it has. See camera_sizes().
RESOLUTIONS = ["1920x1080", "1280x720", "640x480"]
# Millimetres in one of each unit. A calibration is always stored as millimetres per pixel.
UNITS = {"mm": 1.0, "µm": 0.001, "in": 25.4, "mil": 0.0254}
REC_FPS = 25                              # frame rate of recorded videos
# Settings that belong to this computer. All other settings travel with an open project.
LOCAL_KEYS = ("folder", "projects", "geometry", "toured", "project", "recent", "theme", "update_check",
              "microscope", "controls", "camera_names", "no_effect", "search_engine")
log = logging.getLogger("microscope")
# The Project log window shows at most so many entries, so it stays fast. The export has all of them.
LOG_ROWS = 2000
# Files of a project that open without a question, next to pictures and videos. Any other type can be a program.
DOCUMENTS = (".pdf", ".txt", ".csv")

# The image adjustments at their neutral values. With these values adjust() changes nothing.
# wb holds the white balance gains in the order blue, green, red, like the pixels of OpenCV.
DEFAULT_ADJ = dict(brightness=0.0, contrast=1.0, gamma=1.0, saturation=1.0, sharpen=0.0,
                   denoise=0.0, clahe=0.0, wb=[1.0, 1.0, 1.0], mode="Normal",
                   peaking=False, peak_level=40.0)
# The ends of the slider of each adjustment. A value from a file is kept between them too.
ADJ_RANGES = dict(brightness=(-0.5, 0.5), contrast=(0.3, 3), gamma=(0.3, 3), saturation=(0, 3), sharpen=(0, 3),
                  clahe=(0, 6), denoise=(0, 0.95), peak_level=(5, 120))
MODES = ["Normal", "Greyscale", "Negative", "False colour", "Edges", "Red only", "Green only", "Blue only"]
COMPARE = ["Off", "Split", "Blend", "Difference", "Highlight", "Blink"]
# The colours of a measurement with a tolerance: inside it, and outside it.
TOL_OK, TOL_OUT = "#3ddc84", "#ff4d4d"


# The mouse events that mean "right-click". A Mac mouse sends button 2 for it, and a Mac
# with a one-button mouse uses Control and a click.
RIGHT_CLICK = ("<Button-2>", "<Control-Button-1>") if sys.platform == "darwin" else ("<Button-3>",)


# ------------------------------------------------------------ camera listing
def list_cameras_other():
    """The camera list for Linux and macOS, in the same form as list_cameras().

    Linux lists each camera as /sys/class/video4linux/videoN, and N is the number that
    OpenCV uses. The name comes from the file "name". The USB ids come from the files
    idVendor and idProduct of the USB device, written here in the Windows form
    ("vid_349c&pid_3601"), so "Auto" finds the microscope in the same way. A number with no
    camera gets ("Camera", ""), so the positions stay right.

    macOS gives no list without an extra package. So this function offers four numbered
    cameras, with no USB ids. The app then asks the user which one is the microscope.
    """
    if not sys.platform.startswith("linux"):
        return [(f"Camera {i}", "") for i in range(4)]
    found = {}
    for node in Path("/sys/class/video4linux").glob("video*"):
        try:
            n = int(node.name[5:])
            name = (node / "name").read_text("utf-8", "replace").strip() or "Camera"
        except (OSError, ValueError):
            continue
        ids = ""
        try:                              # device -> the USB interface, its parent -> the USB device
            usb = (node / "device").resolve().parent
            ids = f"vid_{(usb / 'idVendor').read_text().strip()}&pid_{(usb / 'idProduct').read_text().strip()}".lower()
        except OSError:
            pass                          # not a USB camera
        found[n] = (f"{name} ({n})", ids or f"video{n}")
    return [found.get(i, ("Camera", "")) for i in range(max(found) + 1)] if found else []


def walk_cameras(visit):
    """Call visit(i, moniker, call, guid) for each DirectShow camera. For Windows only.

    i is the camera number for cv2.VideoCapture(i, cv2.CAP_DSHOW). The moniker is a handle to
    a camera that is not opened yet. visit() must not keep it. Returns the list of the
    results of visit(), or an empty list when there is no camera.

    DirectShow is a COM library. This function calls COM directly through ctypes, so the app
    needs no extra package. A COM object is a pointer to a table of function pointers. Each
    method has a fixed position (slot) in that table. Slots 0 to 2 are the same for every
    object: QueryInterface, AddRef and Release. The other slots used here are:
        ICreateDevEnum  slot 3  CreateClassEnumerator
        IEnumMoniker    slot 3  Next
    visit() gets two helpers for its own calls:
        guid(text)                      the GUID for its text form, without the curly brackets
        call(obj, slot, types, *args)   calls a method and returns its result code. types lists
                                        the ctypes types of the arguments. 0 means success.
    """
    ole = ctypes.OleDLL("ole32")
    P, HR = ctypes.c_void_p, ctypes.c_long        # any pointer, and the result code of a COM method

    class GUID(ctypes.Structure):
        """The 16 bytes of a COM class id or interface id."""
        _fields_ = [("b", ctypes.c_ubyte * 16)]

    def guid(s):
        """Return a COM id, given as text without braces, as a GUID."""
        g = GUID()
        ole.CLSIDFromString(ctypes.c_wchar_p("{" + s + "}"), ctypes.byref(g))
        return g

    def call(obj, slot, types, *args):
        """Call the method number slot of a COM object. types are the types of args. Returns the HRESULT."""
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(P))).contents
        return ctypes.WINFUNCTYPE(HR, P, *types)(table[slot])(obj, *args)

    results = []
    # COM must be started on each thread that uses it. Stop it again at the end only when this
    # call started it.
    try:
        ole.CoInitialize(None)
        inited = True
    except OSError:                       # already initialised in another mode: usable
        inited = False
    dev, enum = P(), P()
    try:
        # Step 1: make the "system device enumerator" and ask it for the ICreateDevEnum interface.
        # Step 2: ask it for a list of all devices in the category "video input device".
        #         A result other than 0 means the category is empty: there is no camera.
        # Step 3: take the devices one by one, each as a moniker.
        # Every object that COM hands out must be released (slot 2), or it leaks.
        ole.CoCreateInstance(ctypes.byref(guid("62BE5D10-60EB-11D0-BD3B-00A0C911CE86")), None, 1,
                             ctypes.byref(guid("29840822-5B84-11D0-BD3B-00A0C911CE86")), ctypes.byref(dev))
        cat = guid("860BB310-5D01-11D0-BD3B-00A0C911CE86")
        if call(dev, 3, (P, P, ctypes.c_ulong), ctypes.byref(cat), ctypes.byref(enum), 0) != 0:
            return []
        while True:
            mon = P()
            if call(enum, 3, (ctypes.c_ulong, P, P), 1, ctypes.byref(mon), None) != 0:
                break
            try:
                results.append(visit(len(results), mon, call, guid))
            finally:
                call(mon, 2, ())
    finally:
        for o in (enum, dev):
            if o:
                call(o, 2, ())
        if inited:
            ole.CoUninitialize()
    return results


def list_cameras():
    """[(name, device path)] in the same order OpenCV's DirectShow indexes use.

    OpenCV opens a camera by number only, and it gives no names. This function asks DirectShow
    for the same list, so the app can show names and find the microscope by its USB id.
    Position i in the returned list is camera number i for cv2.VideoCapture(i, cv2.CAP_DSHOW).

    Returns an empty list when there is no camera. On Linux and macOS, list_cameras_other()
    does this work.
    A camera whose name cannot be read is listed as ("Camera", ""), so the numbers stay right.
    Called on the camera thread, at the start of each connection.

    The COM slots used here (see walk_cameras) are:
        IMoniker        slot 9  BindToStorage
        IPropertyBag    slot 3  Read
    """
    if os.name != "nt":
        return list_cameras_other()
    aut, P = ctypes.WinDLL("oleaut32"), ctypes.c_void_p

    class VARIANT(ctypes.Structure):
        """The COM value container. vt is the type of the value. For text (vt 8), p points to the text."""
        _fields_ = [("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3), ("p", P), ("p2", P)]

    aut.VariantClear.argtypes = [P]

    def visit(_, mon, call, guid):
        """Read the name for the user, and the device path with the USB ids, from the property bag."""
        info, bag, bag_id = [], P(), guid("55272A00-42CB-11CE-8135-00AA004BB851")
        if call(mon, 9, (P, P, P, P), None, None, ctypes.byref(bag_id), ctypes.byref(bag)) == 0:
            for prop in ("FriendlyName", "DevicePath"):
                v = VARIANT()
                ok = call(bag, 3, (ctypes.c_wchar_p, P, P), prop, ctypes.byref(v), None) == 0
                # vt 8 is a text value (BSTR). Copy the text, then let COM free its own copy.
                info.append(ctypes.wstring_at(v.p) if ok and v.vt == 8 and v.p else "")
                aut.VariantClear(ctypes.byref(v))
            call(bag, 2, ())
        return tuple(info) if len(info) == 2 else ("Camera", "")
    return walk_cameras(visit)


def camera_id(name, path):
    """Return the text that tells one camera model from another, for the calibrations.

    name, path  one entry of list_cameras().

    This is the USB id, for example "vid_349c&pid_3601". It stays the same at another USB port
    and on another computer. Two microscopes of one model have the same id, so the app cannot
    tell them apart. A camera without a USB id is known by its name.
    """
    m = re.search(r"vid_[0-9a-f]{4}&pid_[0-9a-f]{4}", path.lower())
    return m.group() if m else name


def camera_label(names, ident, usb):
    """Return the name to show for a camera: the one that the user gave it, or else its USB name.

    names  the setting "camera_names": camera_id() -> {"name": ..., "usb": ...}. It comes from
           a file that can be edited by hand, so nothing in it is trusted.
    ident  the camera_id().
    usb    the USB name, as list_cameras() gives it.
    """
    entry = names.get(ident)
    name = entry.get("name") if isinstance(entry, dict) else None
    return name if isinstance(name, str) and name else usb


def camera_name_problem(text, ident, usb, names, idents):
    """Return why the user cannot give this name to a camera, in words for the user, or "".

    text, ident, usb  the new name, and the camera that gets it.
    names             the setting "camera_names", see camera_label().
    idents            the cameras that are connected: USB name -> camera_id().

    Two cameras with one name look the same in the camera list, so the function refuses that.
    """
    if len(text) > CAMERA_NAME_MAX:
        return f"The name is too long. Use {CAMERA_NAME_MAX} characters or fewer."
    taken = {AUTO}
    for other, entry in names.items():
        if other != ident and isinstance(entry, dict):
            taken |= {v for v in (entry.get("name"), entry.get("usb")) if isinstance(v, str)}
    taken |= {n for n, i in idents.items() if i != ident and n != usb}
    if text.casefold() in {n.strip().casefold() for n in taken}:
        return f"A different camera has the name '{text}'."
    return ""


def auto_camera(cams, remembered):
    """Return the number of the camera that "Auto" uses, or None when no camera is known to be a microscope.

    cams        the result of list_cameras().
    remembered  the camera_id() of the last camera that the user selected and that gave a
                picture, or "".

    The remembered camera comes first, then the model with MICROSCOPE_ID. Any other camera can
    be the webcam of a laptop. The app must not start that one without a question.
    """
    ids = [camera_id(*c) for c in cams]
    for wanted in (remembered, MICROSCOPE_ID):
        if wanted and wanted in ids:
            return ids.index(wanted)
    return None


def camera_sizes(index):
    """Return all picture sizes of camera number index, for example ["3840x2160", "1920x1080"].

    The largest size is first. The list comes from the camera driver, so it is complete, and
    the camera does not have to start. The list is empty when the driver gives none, and on
    Linux and macOS. The app then offers the sizes in RESOLUTIONS.

    The COM slots used here (see walk_cameras) are:
        IMoniker         slot 8   BindToObject             gives the camera as an IBaseFilter
        IBaseFilter      slot 10  EnumPins                 a pin is an output of the camera
        IEnumPins        slot 3   Next
        IPin             slot 9   QueryDirection
        IKsPropertySet   slot 4   Get                      tells what a pin is for
        IAMStreamConfig  slot 5   GetNumberOfCapabilities
        IAMStreamConfig  slot 6   GetStreamCaps            one format of the pin
    """
    if os.name != "nt":
        return []
    P, ref, U = ctypes.c_void_p, ctypes.byref, ctypes.c_ulong
    free = ctypes.windll.ole32.CoTaskMemFree
    free.argtypes, free.restype = [P], None

    class MEDIA(ctypes.Structure):
        """AM_MEDIA_TYPE: one format. form points to the details, kind tells their layout."""
        _fields_ = [("major", ctypes.c_ubyte * 16), ("sub", ctypes.c_ubyte * 16), ("fixed", ctypes.c_int),
                    ("temporal", ctypes.c_int), ("sample", U), ("kind", ctypes.c_ubyte * 16),
                    ("unk", P), ("size", U), ("form", P)]

    def visit(i, mon, call, guid):
        """walk_cameras() calls this for each camera. Return the sizes of the camera with the number index."""
        found = set()
        if i != index:
            return found
        # The place of the width in the two layouts, VIDEOINFOHEADER and VIDEOINFOHEADER2.
        # The height follows the width.
        layouts = {bytes(guid("05589F80-C356-11CE-BF01-00AA0055595A").b): 52,
                   bytes(guid("F72A76A0-EB0A-11D0-ACE4-0000C0CC16BA").b): 76}
        capture = bytes(guid("FB6C4281-0353-11D1-905F-0000C0CC16BA").b)

        def ask(obj, iid):
            """Return the interface iid of the COM object obj, or an empty pointer."""
            out = P()
            call(obj, 0, (P, P), ref(guid(iid)), ref(out))
            return out

        def is_capture(pin):
            """False for an input, and for a pin that is not for live video, such as a still picture pin."""
            way = ctypes.c_int(1)
            call(pin, 9, (P,), ref(way))
            if way.value != 1:
                return False
            props = ask(pin, "31EFAC30-515C-11D0-A9AA-00AA0061BE93")
            if not props:
                return True
            what, got = (ctypes.c_ubyte * 16)(), U()
            bad = call(props, 4, (P, U, P, U, P, U, P), ref(guid("9B00F101-1567-11D1-B3F1-00AA003761C5")), 0,
                       None, 0, ref(what), 16, ref(got))
            call(props, 2, ())
            return bool(bad) or bytes(what) == capture

        def read_pin(pin):
            """Add the sizes of all formats of the pin to found."""
            conf = ask(pin, "C6E13340-30AC-11D0-A18C-00A0C9118956")
            if not conf:
                return
            n, size = ctypes.c_int(), ctypes.c_int()
            if call(conf, 5, (P, P), ref(n), ref(size)) == 0:
                caps = (ctypes.c_ubyte * max(size.value, 256))()
                for k in range(n.value):
                    mt = ctypes.POINTER(MEDIA)()
                    if call(conf, 6, (ctypes.c_int, P, P), k, ref(mt), ref(caps)) != 0 or not mt:
                        continue
                    m = mt.contents
                    at = layouts.get(bytes(m.kind))
                    if at and m.form and m.size >= at + 8:
                        w, h = (ctypes.c_int * 2).from_address(m.form + at)
                        if w > 0 and h:           # a negative height only means "top row first"
                            found.add((w, abs(h)))
                    if m.form:
                        free(m.form)
                    if m.unk:
                        call(P(m.unk), 2, ())
                    free(ctypes.cast(mt, P))
            call(conf, 2, ())

        cam, pins = P(), P()
        if call(mon, 8, (P, P, P, P), None, None, ref(guid("56A86895-0AD4-11CE-B03A-0020AF0BA770")), ref(cam)) != 0:
            return found
        if call(cam, 10, (P,), ref(pins)) == 0:
            while True:
                pin = P()
                if call(pins, 3, (U, P, P), 1, ref(pin), None) != 0:
                    break
                if is_capture(pin):
                    read_pin(pin)
                call(pin, 2, ())
            call(pins, 2, ())
        call(cam, 2, ())
        return found
    sizes = set().union(*walk_cameras(visit))
    return [f"{w}x{h}" for w, h in sorted(sizes, key=lambda s: (s[0] * s[1], s[0]), reverse=True)]


def best_size(wanted, sizes):
    """Return the size to use: wanted when the camera has it, else the nearest smaller one.

    wanted, and each item of sizes, is text such as "1920x1080". When all sizes are larger
    than wanted, the smallest is used. An empty list means "not known", and gives wanted.
    """
    if not sizes or wanted in sizes:
        return wanted

    def area(s):
        """Return the number of pixels of a size such as "1920x1080"."""
        w, h = map(int, s.split("x"))
        return w * h
    smaller = [s for s in sizes if area(s) <= area(wanted)]
    return max(smaller, key=area) if smaller else min(sizes, key=area)


# ------------------------------------------------------------ image functions
def orient(img, k, flip):
    """Return img turned k quarter turns clockwise, and then mirrored left to right when flip is set.

    (k, flip) is the orientation that the app stores in Engine.orient and in the settings.
    """
    k %= 4
    if k:
        img = cv2.rotate(img, (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE)[k - 1])
    return cv2.flip(img, 1) if flip else img


def build_lut(p):
    """Return the lookup table for white balance, contrast, brightness and gamma.

    p is an adjustments dict like DEFAULT_ADJ. The table has one column of 256 values per colour
    channel, in the shape cv2.LUT needs. Each of these four adjustments depends only on the
    value of one pixel channel. So the app computes the result once for all 256 possible values,
    and then looks every pixel up. That is much faster than the same math on every pixel.

    For each channel, with values from 0 to 1: multiply by the white balance gain, stretch
    around mid grey by the contrast, add the brightness, limit to 0..1, then apply gamma.
    """
    x = np.arange(256) / 255.0
    lut = np.empty((1, 256, 3), np.uint8)
    for c in range(3):
        y = (x * p["wb"][c] - 0.5) * p["contrast"] + 0.5 + p["brightness"]
        lut[0, :, c] = np.round(np.clip(y, 0, 1) ** (1 / p["gamma"]) * 255)
    return lut


@functools.lru_cache(2)
def peaking_picture(shape):
    """Return a picture of this shape in the red of focus peaking. It is kept, so do not change it."""
    return np.full(shape, (40, 40, 255), np.uint8)


def adjust(img, p):
    """Apply all image adjustments to a BGR image. Never changes the input.

    img  the picture, already in the orientation shown.
    p    an adjustments dict like DEFAULT_ADJ.

    Returns a new picture. When every adjustment is neutral, it returns img itself, so a
    caller that wants to draw on the result must copy it first.
    Called on the engine thread for the live picture, on the file-work thread for a focus
    stack, and on the UI thread for the animations of the help.

    The order of the steps is fixed: tone and white balance, colour strength, local contrast,
    sharpen, view mode, and focus peaking last so that its red marks stay pure red.
    Each step is skipped when its value is neutral. That keeps the live picture fast.
    """
    if p["brightness"] or p["contrast"] != 1 or p["gamma"] != 1 or list(p["wb"]) != [1, 1, 1]:
        img = cv2.LUT(img, build_lut(p))
    # Colour strength. w holds the weights that turn blue, green and red into grey. The matrix
    # mixes each channel with that grey: s = 0 gives all grey, 1 no change, above 1 more colour.
    if p["saturation"] != 1:
        s, w = p["saturation"], np.array([0.114, 0.587, 0.299])
        img = cv2.transform(img, np.eye(3) * s + np.tile(w, (3, 1)) * (1 - s))
    # Local contrast (CLAHE) stretches the contrast inside each of 8 x 8 tiles. It works on the
    # lightness channel of the LAB colour space only, so the colours stay as they are.
    if p["clahe"] > 0:
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        L = cv2.createCLAHE(p["clahe"], (8, 8)).apply(cv2.extractChannel(lab, 0))
        cv2.insertChannel(L, lab, 0)
        img = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    # Sharpen with an unsharp mask: add the difference between the picture and a blurred copy.
    if p["sharpen"] > 0:
        img = cv2.addWeighted(img, 1 + p["sharpen"], cv2.GaussianBlur(img, (0, 0), 2), -p["sharpen"], 0)
    mode = p["mode"]
    if mode != "Normal":
        if mode == "Negative":
            img = cv2.bitwise_not(img)
        elif mode.endswith("only"):
            ch = cv2.extractChannel(img, {"Blue": 0, "Green": 1, "Red": 2}[mode.split()[0]])
            img = cv2.cvtColor(ch, cv2.COLOR_GRAY2BGR)
        else:
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            if mode == "False colour":
                img = cv2.applyColorMap(g, cv2.COLORMAP_TURBO)
            else:
                if mode == "Edges":
                    g = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 0), 40, 110)
                img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    # Focus peaking: paint the pixels red where the picture changes fast (a strong Laplacian).
    # Only edges that are in focus change that fast. The small blur first keeps sensor noise out.
    if p["peaking"]:
        g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        edge = cv2.convertScaleAbs(cv2.Laplacian(g, cv2.CV_16S, ksize=3))
        # OpenCV copies with a mask many times faster than NumPy sets the pixels of a mask.
        sharp = cv2.compare(edge, float(p["peak_level"]), cv2.CMP_GT)
        img = cv2.copyTo(peaking_picture(img.shape), sharp, img.copy())
    return img


def compare(img, ref, mode, pos, valid=None):
    """Return img combined with the reference picture ref, for the Compare tab.

    mode  one of COMPARE.
    pos   the slider of the Compare tab, from 0 to 1. Its meaning depends on the mode:
          Split       the place of the split line. The reference is on the left of the yellow line.
          Blend       the share of the reference in the mix.
          Difference  the strength: the difference is shown 1 to 5 times stronger.
          Highlight   the sensitivity: the areas that differ are marked in red.
          Blink       not used. The two pictures take turns, half a second each.
    valid  a mask that is 255 where img shows the part, or None for the full picture. After the
          pictures are lined up, a strip at the edges is empty. It must not show as a difference.

    Returns img itself when there is no reference, the mode is "Off", or the two pictures do not
    have the same size. Never changes the inputs.
    """
    if ref is None or mode == "Off" or ref.shape != img.shape:
        return img
    if mode == "Split":
        out, x = img.copy(), int(img.shape[1] * pos)
        out[:, :x] = ref[:, :x]
        out[:, max(0, x - 1):x + 1] = (0, 255, 255)
        return out
    if mode == "Blend":
        return cv2.addWeighted(ref, pos, img, 1 - pos, 0)
    if mode == "Difference":
        return cv2.convertScaleAbs(cv2.bitwise_and(*[cv2.absdiff(img, ref)] * 2, mask=valid), alpha=1 + 4 * pos)
    if mode == "Highlight":
        return analysis.highlight(img, ref, 60 - 50 * pos, valid)
    return ref if int(time.time() * 2) % 2 else img


def focus_score(img):
    """Return a number that is higher when the picture is sharper. It drives the focus meter.

    The score is the variance of the Laplacian (the second derivative) of the middle half of the
    picture. A sharp picture has strong, fast changes. The number has no unit and depends on
    the part, so the app shows it only relative to the best value seen (App.focus_peak).
    """
    h, w = img.shape[:2]
    g = cv2.cvtColor(img[h // 4:h * 3 // 4, w // 4:w * 3 // 4], cv2.COLOR_BGR2GRAY)
    return float(cv2.meanStdDev(cv2.Laplacian(g, cv2.CV_16S))[1][0, 0]) ** 2


def white_balance(img, xy=None):
    """Channel gains that make the picked spot (or the whole image) neutral.

    img  a BGR picture without adjustments.
    xy   a point in image pixels. The function then uses the 17 x 17 pixels around it.
         Without xy it uses the whole picture.

    Returns three gains in the order blue, green, red, for the "wb" adjustment. Each gain brings
    the mean of its channel to the mean of all three, so the area becomes grey. The gains are
    limited to 0.3..3, so a wrong pick cannot ruin the picture.
    """
    if xy:
        x, y = map(int, xy)
        img = img[max(0, y - 8):y + 9, max(0, x - 8):x + 9]
    m = np.maximum(img.reshape(-1, 3).mean(0), 1.0)
    return [round(float(v), 3) for v in np.clip(m.mean() / m, 0.3, 3.0)]


def focus_stack(frames, with_depth=False):
    """Merge frames taken at different focus heights into one all-sharp image.

    frames      two or more raw camera frames of the same size (BGR, no orientation, no adjustments).
    with_depth  True returns (picture, depth). "depth" holds, for each pixel, the number of
                the frame that was sharpest there. The height map is made from it.

    Returns one picture of the same size. This is slow, so the app runs it on the file-work thread.

    The function has two steps for each frame:
    1. Align. Turning the focus wheel moves and scales the view a little. The function finds the
       affine transform that fits the frame onto the middle frame of the series, and warps the
       frame with it. The middle frame is the base because it is the closest to all others.
       The search runs on grey copies 480 pixels wide, which is much faster and precise enough.
    2. Pick the sharpest. For every pixel the function keeps the colour of the frame that is
       sharpest at that place. "best" holds the highest sharpness seen so far for each pixel.
    """
    h, w = frames[0].shape[:2]
    f = 480 / w                           # scale from full size to the small copies

    def small(im):
        """Return a grey copy of im, 480 pixels wide, for the alignment search."""
        return cv2.cvtColor(cv2.resize(im, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)

    base_i = len(frames) // 2
    base = small(frames[base_i])
    best, out = None, None
    for i, im in enumerate(frames):
        if i != base_i:                   # refocusing shifts and scales the view slightly
            # The ECC search starts from "no change" and returns a 2 x 3 matrix. The matrix was
            # found on the small copies. Its shift column is in small pixels, so divide it by f
            # to get full-size pixels. The other four numbers (scale, turn) do not depend on size.
            # The matrix maps base positions to frame positions, so WARP_INVERSE_MAP uses it as
            # it is to bring the frame onto the base. When the search fails (for example on a
            # frame with no detail), the frame is used as it is.
            try:
                m = np.eye(2, 3, dtype=np.float32)
                _, m = cv2.findTransformECC(base, small(im), m, cv2.MOTION_AFFINE, (3, 60, 1e-5), None, 15)
                m[:, 2] /= f
                im = cv2.warpAffine(im, m, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                    borderMode=cv2.BORDER_REPLICATE)
            except cv2.error:
                pass
        # e is the sharpness of each pixel: the size of the Laplacian, spread over the area around
        # it. Without the spreading, the choice would jump from frame to frame at single pixels
        # and the result would look noisy.
        g = cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        e = cv2.GaussianBlur(np.abs(cv2.Laplacian(g, cv2.CV_32F)), (0, 0), 5)
        if best is None:
            best, out, depth = e, im.copy(), np.zeros((h, w), np.uint8)
        else:
            mask = e > best
            out[mask], best[mask], depth[mask] = im[mask], e[mask], i
    return (out, depth) if with_depth else out


# ------------------------------------------------------------ measuring
def parse_length(text):
    """'2.5', '1/8' or '1 1/2' -> float; raises ValueError when not positive.

    The parts between spaces are added, so "1 1/2" is 1.5. A decimal comma works like a point.
    Text that is not a number also raises ValueError.
    """
    try:
        v = float(sum(Fraction(t) for t in text.replace(",", ".").split()))
    except ZeroDivisionError:
        raise ValueError(text) from None
    if not v > 0:
        raise ValueError(text)
    return v


def nice_step(target):
    """Return the largest round number (1, 2 or 5 times a power of ten) that is not above target.

    The grid and the scale bar use it, so they show values like 0.5 or 20 and not 0.4371.
    target must be above zero.
    """
    e = 10 ** math.floor(math.log10(target))
    return max((m * e for m in (1, 2, 5) if m * e <= target * 1.0001), default=e)


def fmt_len(px, mmpp, unit):
    """Return a length of px pixels as text in the unit, or in pixels when mmpp (mm per pixel) is not set."""
    return f"{px:.0f} px" if not mmpp else f"{px * mmpp / UNITS[unit]:.4g} {unit}"


def fmt_area(px2, mmpp, unit):
    """Return an area of px2 square pixels as text in the unit squared, or in pixels when mmpp is not set."""
    return f"{px2:.0f} px²" if not mmpp else f"{px2 * (mmpp / UNITS[unit]) ** 2:.4g} {unit}²"


def tolerance(a, mmpp):
    """Check a Distance mark against its tolerance.

    A mark has a tolerance when it has the key "tol": (nominal, allowed difference), both in
    millimetres. Returns (inside, difference in mm), or None when the mark has no tolerance
    or the picture is not calibrated.
    """
    tol = a.get("tol")
    if not tol or not mmpp or a["type"] != "Distance" or len(a["pts"]) < 2:
        return None
    diff = math.dist(a["pts"][0], a["pts"][-1]) * mmpp - tol[0]
    return abs(diff) <= tol[1] + 1e-9, diff


@functools.lru_cache(maxsize=2000)
def label_point(pts):
    """Return the place for the label of an outline: a point inside it.

    pts  the corners as a tuple of tuples, so the result can be remembered. The marks are
         drawn again for each new picture, and their corners stay the same.

    The mean of the corners is the best place when it is well inside the shape. A shape with a
    bend can have its mean outside. The label then goes to a point far from the border. A long
    shape has many such points, and the one nearest to the mean is used.
    """
    c = (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))
    outline = np.array(pts, np.float32)
    low = outline.min(axis=0)
    size = float((outline.max(axis=0) - low).max())
    if size <= 0:
        return c
    for grid in (200, 1000):              # the fine grid is only for very thin shapes
        # Draw the shape on a small grid. The distance transform then gives the distance of
        # each cell to the border. The 1 leaves an empty edge around the shape.
        s = grid / size
        cells = np.zeros((grid + 3, grid + 3), np.uint8)
        cv2.fillPoly(cells, [np.round((outline - low) * s + 1).astype(np.int32)], 255)
        depth = cv2.distanceTransform(cells, cv2.DIST_L2, 3)
        far = float(depth.max())
        if cv2.pointPolygonTest(outline, c, True) >= far / s / 2:
            return c
        rows, cols = np.nonzero(depth >= far * 0.8)
        x, y = (cols - 1) / s + low[0], (rows - 1) / s + low[1]
        i = int(np.argmin(np.hypot(x - c[0], y - c[1])))
        p = (float(x[i]), float(y[i]))
        if cv2.pointPolygonTest(outline, p, False) >= 0:
            return p
    return min(pts, key=lambda q: math.dist(q, c))    # thinner than one cell: use a corner


def place_labels(boxes, movable):
    """Move labels that cover each other. Returns the shift (dx, dy) of each label, in the same order.

    boxes    (centre x, centre y, width, height) of each label, in the pixels of the painter.
    movable  True for each label that can move. The labels of object outlines can. All
             other labels stay, because their place has a meaning, and the others avoid them.

    A label moves to the nearest free place around it. When there is none near, it stays: a
    label that is far from its object would be harder to read than one that is covered.
    """
    if len(boxes) < 2 or not any(movable):
        return [(0.0, 0.0)] * len(boxes)
    x, y = boxes[0][:2]                   # relative places, so a moved view needs no new search
    return _place_labels(tuple((round(b[0] - x), round(b[1] - y), round(b[2]), round(b[3])) for b in boxes),
                         tuple(movable))


@functools.lru_cache(maxsize=8)
def _place_labels(boxes, movable):
    """The search of place_labels(). The result is remembered, because most pictures have the same labels."""
    shifts = [(0.0, 0.0)] * len(boxes)
    # The free places to try, as shares of the size of the label, the nearest first.
    steps = np.array([(i * 0.55, j * 1.0) for i in range(-3, 4) for j in range(-5, 6)])
    done = np.empty((len(boxes), 4))      # the labels that have their final place
    n = 0
    for i in sorted(range(len(boxes)), key=lambda i: movable[i]):     # the fixed labels first
        x, y, w, h = boxes[i]
        if movable[i] and n:
            def free(at):
                """For each place in at: True when no finished label is there."""
                gap = np.abs(at[:, None, :] - done[None, :n, :2]) - (done[None, :n, 2:] + (w, h)) / 2
                return ~(gap < 0).all(axis=2).any(axis=1)
            if not free(np.array([[x, y]], float))[0]:
                off = steps * (w + 2, h + 2)
                off = off[np.argsort(np.hypot(*off.T), kind="stable")]
                ok = np.flatnonzero(free(off + (x, y)))
                if len(ok):
                    shifts[i] = tuple(map(float, off[ok[0]]))
        done[n] = x + shifts[i][0], y + shifts[i][1], w, h
        n += 1
    return shifts


def primitives(a, mmpp, unit):
    """Shapes for one annotation, in image pixels; shared by screen and saved files.

    a     one mark: a dict with "type" (a tool name from TOOLS), "pts" (its points in image
          pixels), "color", "text" for an Arrow or a Note, and "tol" for a Distance with a
          tolerance (see tolerance()).
    mmpp  millimetres per pixel, or None when not calibrated. Sizes then show in pixels.
    unit  a key of UNITS.

    Returns a list of simple shapes. Two painters draw them: App.draw on the screen canvas and
    render_overlay into saved pictures and videos. Because both use this one list, a saved
    picture always shows the same marks and numbers as the screen. The shapes are:
        ("line", [points])            a line through all the points
        ("cap", at, towards)          a short cross line at the end "at" of a distance line
        ("circle", centre, radius)
        ("arrow", from, to)           a line with an arrow head at "to"
        ("text", position, string)    a label with its centre at the position. A fourth value
                                      True means that place_labels() can move it.

    The meaning of the points depends on the type:
        Distance, Rectangle, Arrow   the two ends of the drag
        Circle                       the centre, then a point on the edge
        Angle                        one end, the corner, the other end
        Area                         the corners of the outline, in order
        Note                         the place of the text
    A mark that is still being drawn can have fewer points than its type needs. Then the
    function returns only the lines, without a label.
    """
    t, pts = a["type"], a["pts"]
    p0, p1 = pts[0], pts[-1]
    mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    d = math.dist(p0, p1)
    if t == "Distance":
        label, state = fmt_len(d, mmpp, unit), tolerance(a, mmpp)
        if state:
            label += "\nOK" if state[0] else f"\nOUT {state[1] / UNITS[unit]:+.3g} {unit}"
        return [("line", [p0, p1]), ("cap", p0, p1), ("cap", p1, p0), ("text", mid, label)]
    if t == "Rectangle":
        w, h = abs(p1[0] - p0[0]), abs(p1[1] - p0[1])
        label = f"{fmt_len(w, mmpp, unit)} × {fmt_len(h, mmpp, unit)}\n{fmt_area(w * h, mmpp, unit)}"
        return [("line", [p0, (p1[0], p0[1]), p1, (p0[0], p1[1]), p0]), ("text", mid, label)]
    if t == "Circle":
        return [("circle", p0, d), ("line", [p0, p1]),
                ("text", p0, f"Ø {fmt_len(2 * d, mmpp, unit)}\n{fmt_area(math.pi * d * d, mmpp, unit)}")]
    if t == "Angle":
        out = [("line", list(pts))]
        # The angle at the corner pts[1]: the difference between the directions of its two arms,
        # brought into the range 0..180 degrees. An arm of zero length has no direction.
        if len(pts) == 3 and math.dist(pts[0], pts[1]) and math.dist(pts[1], pts[2]):
            u, v = (math.atan2(q[1] - pts[1][1], q[0] - pts[1][0]) for q in (pts[0], pts[2]))
            deg = abs(math.degrees(u - v)) % 360
            out.append(("text", pts[1], f"{min(deg, 360 - deg):.1f}°"))
        return out
    if t == "Area":
        out = [("line", list(pts) + [p0])]
        # nxt pairs each corner with the next one, and the last with the first. The area comes
        # from the shoelace formula, which works for any outline that does not cross itself.
        if len(pts) > 2:
            nxt = list(pts[1:]) + [p0]
            area = abs(sum(a_[0] * b[1] - b[0] * a_[1] for a_, b in zip(pts, nxt))) / 2
            per = sum(math.dist(a_, b) for a_, b in zip(pts, nxt))
            c = label_point(tuple((float(q[0]), float(q[1])) for q in pts))
            out.append(("text", c, f"{fmt_area(area, mmpp, unit)}\nperimeter {fmt_len(per, mmpp, unit)}", True))
        return out
    if t == "Arrow":
        return [("arrow", p0, p1), ("text", p0, a.get("text", ""))]
    return [("text", p0, a.get("text", ""))]


def guides(region, size, mmpp, unit, show):
    """Crosshair, grid and scale bar. region = visible part of the image.

    region  (x0, y0, x1, y1) in image pixels. On screen this is the part in view. For a saved
            file it is the whole picture.
    size    (width, height) of the picture.
    mmpp    millimetres per pixel, or None when not calibrated.
    unit    a key of UNITS.
    show    which guides to make: a dict with the keys "grid", "cross" and "bar".

    Returns shapes like primitives() does, plus two kinds of its own: ("grid", [two points])
    for a thin grid line and ("bar", [two points]) for the thick scale bar.
    """
    x0, y0, x1, y1 = region
    w, h = size
    out = []
    # Grid: about eight squares across the picture, at a round size in the unit. Without a
    # calibration the squares are 100 pixels. The first pass makes the vertical lines and the
    # second pass the horizontal lines. The start value puts one line through the centre.
    if show.get("grid"):
        step = nice_step(w / 8 * mmpp / UNITS[unit]) * UNITS[unit] / mmpp if mmpp else 100
        for n, length, line in ((w, h, 0), (h, w, 1)):
            v = n / 2 % step
            while v < n:
                out.append(("grid", [(v, 0), (v, length)] if not line else [(0, v), (length, v)]))
                v += step
    if show.get("cross"):
        out += [("line", [(w / 2, 0), (w / 2, h)]), ("line", [(0, h / 2), (w, h / 2)])]
    # Scale bar: a round length of about a quarter of the visible width, near the bottom left
    # corner of the visible region. So the bar stays in view and readable at any zoom.
    if show.get("bar") and mmpp:
        val = nice_step((x1 - x0) * 0.25 * mmpp / UNITS[unit])
        px = val * UNITS[unit] / mmpp
        bx, by = x0 + (x1 - x0) * 0.03, y1 - (y1 - y0) * 0.04
        out += [("bar", [(bx, by), (bx + px, by)]), ("text", (bx + px / 2, by - (y1 - y0) * 0.035), f"{val:g} {unit}")]
    return out


def arrow_head(a, b, size):
    """Return the two back corners of the arrow head at b, for an arrow that runs from a to b."""
    ang = math.atan2(a[1] - b[1], a[0] - b[0])
    return [(b[0] + size * math.cos(ang + s), b[1] + size * math.sin(ang + s)) for s in (0.45, -0.45)]


def cap_ends(a, b, size):
    """Return the two ends of the short cross line at a, at a right angle to the line from a to b.

    The cross line reaches size to each side. It shows exactly where a distance line ends.
    """
    d = math.dist(a, b) or 1
    nx, ny = -(b[1] - a[1]) / d * size, (b[0] - a[0]) / d * size
    return [(a[0] - nx, a[1] - ny), (a[0] + nx, a[1] + ny)]


def render_overlay(size, items):
    """items = [(colour, primitives)] -> (BGR layer, mask), or None when empty.

    size   (width, height) of the picture the marks go onto.
    items  a list of (colour, shapes), with shapes from primitives() and guides().

    Returns the marks as a picture of that size, and a mask that is 255 where a mark is and 0
    elsewhere. burn() copies the marked pixels onto a picture. A video uses one overlay for many
    frames, which is why this function does not draw onto a picture directly.
    Line width and text size grow with the picture, so marks look the same at each resolution.
    Called on the file-work thread for snapshots and on the UI thread for a recording.
    """
    if not items:
        return None
    # Draw with Pillow on a see-through layer. Pillow draws text with a real font, and the
    # alpha channel of the layer becomes the mask at the end.
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lw = max(2, size[0] // 640)
    try:
        font = ImageFont.truetype("segoeui.ttf", max(13, size[0] // 65))
    except OSError:
        font = ImageFont.load_default(max(13, size[0] // 65))
    texts = []
    for col, prims in items:
        for pr in prims:
            k = pr[0]
            if k == "text":
                if pr[2]:
                    texts.append((col, pr))
            elif k == "circle":
                (x, y), r = pr[1], pr[2]
                d.ellipse((x - r, y - r, x + r, y + r), outline=col, width=lw)
            elif k == "cap":
                d.line(cap_ends(pr[1], pr[2], lw * 5), fill=col, width=lw)
            elif k == "arrow":
                left, right = arrow_head(pr[1], pr[2], lw * 9)
                d.line([pr[1], pr[2]], fill=col, width=lw)
                d.polygon([pr[2], left, right], fill=col)
            else:
                d.line(pr[1], fill=GRID_COLOUR if k == "grid" else col,
                       width={"grid": 1, "bar": lw * 3}.get(k, lw))
    # Labels last, so lines never cross them. A label that moved gets a thin line to its place.
    found = [d.multiline_textbbox(pr[1], pr[2], font=font, anchor="mm", align="center") for _, pr in texts]
    shifts = place_labels([((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[2] - b[0] + 10, b[3] - b[1] + 6) for b in found],
                          [len(pr) > 3 for _, pr in texts])
    for (col, pr), (dx, dy) in zip(texts, shifts):
        if dx or dy:
            d.line([pr[1], (pr[1][0] + dx, pr[1][1] + dy)], fill=col, width=max(1, lw // 2))
    for (col, pr), box, (dx, dy) in zip(texts, found, shifts):
        pos, txt = (pr[1][0] + dx, pr[1][1] + dy), pr[2]
        box = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
        d.rectangle((box[0] - 5, box[1] - 3, box[2] + 5, box[3] + 3), fill=(16, 20, 24, 255))
        d.multiline_text(pos, txt, font=font, fill=col, anchor="mm", align="center")
    arr = np.array(im)
    return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR), (arr[:, :, 3] > 100).astype(np.uint8) * 255


def burn(img, overlay):
    """Return a copy of img with the marks of overlay drawn in. Never changes the input.

    overlay  the result of render_overlay(). When it is None, or made for another picture size,
             the function returns img itself.
    """
    if overlay is None or overlay[0].shape != img.shape:
        return img
    out = img.copy()
    cv2.copyTo(overlay[0], overlay[1], out)
    return out


# ------------------------------------------------------------ files
def save_image(path, bgr, meta):
    """Save a BGR picture as PNG or JPG (chosen by the extension of path), with meta inside the file.

    meta is a small dict, now only {"mm_per_px": value or None}. It is stored as JSON text: in
    a PNG as the text entry "microscope", in a JPG as the comment. So a snapshot remembers its
    scale, and load_image() can measure on it later without a new calibration.
    Called on the file-work thread.
    """
    im, text = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), json.dumps(meta)
    if str(path).lower().endswith(".png"):
        info = PngInfo()
        info.add_text("microscope", text)
        im.save(path, pnginfo=info, compress_level=3)
    else:
        im.save(path, quality=95, subsampling=0, comment=text)


def load_image(path):
    """Read a picture file. Returns (BGR picture, meta).

    meta is {"mm_per_px": value} when the file carries a scale from save_image(). The value is
    None when the scale is missing or not a positive number. meta is {} when the stored text is
    not what save_image() writes (for example a JPG comment from another program).
    Raises an exception when the file is not a picture that Pillow can read.
    """
    with open_picture(path) as im:
        raw = im.info.get("microscope") or im.info.get("comment") or "{}"
        bgr = cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    try:
        meta = json.loads(raw)
        mmpp = float(meta.get("mm_per_px") or 0)
        meta = {"mm_per_px": mmpp if math.isfinite(mmpp) and mmpp > 0 else None}
    except (ValueError, TypeError, AttributeError):
        meta = {}
    return bgr, meta


def area_text(r, alarm=" !"):
    """Return an analysis.AreaResult as text. alarm is the text after the value when it is above the limit."""
    return r.why if r.pct is None else f"{r.pct:.1f} %" + (alarm if r.alarm else "")


def load_areas(path, size):
    """Return the areas that save_ref() stored in a reference picture. Anything that is not valid is left out.

    size  (width, height) of the picture. Each area must be inside it.
    """
    out = []
    try:
        with open_picture(path) as im:
            data = json.loads(im.info.get("microscope") or "{}").get("areas", [])
        for a in data:
            x0, y0, x1, y1 = (float(v) for v in a["box"])
            limit = float(a["limit"])
            if 0 <= x0 < x1 <= size[0] and 0 <= y0 < y1 <= size[1] and 0 <= limit <= 100:
                out.append({"name": str(a["name"])[:40], "limit": limit, "box": [x0, y0, x1, y1]})
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        log.exception("areas of the reference")
    return out


def number(v):
    """True for a normal number: not a truth value, not infinite and not "not a number"."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def checked_setting(key, value, default):
    """Return the saved value of one setting when the app can use it, or default when not.

    key      the name of the setting, see App.load_settings().
    value    the value from a settings file or from a project. It is not trusted.
    default  the value that is in use now. It has the correct type.

    A wrong value would stop the app far from here, for example at each start with that
    project. So each setting with a known set of values is checked against that set.
    """
    if number(default) and number(value):
        value = type(default)(value)                          # JSON can hold 1 for 1.0
    if type(value) is not type(default) or (isinstance(value, float) and not math.isfinite(value)):
        return default
    if key == "adj":
        out = dict(default)
        for k, v in value.items():
            if k in ADJ_RANGES and k in out and number(v):
                out[k] = float(min(max(v, ADJ_RANGES[k][0]), ADJ_RANGES[k][1]))
            elif k == "wb" and k in out and isinstance(v, list) and len(v) == 3 and all(number(x) and x > 0 for x in v):
                out[k] = [float(x) for x in v]
            elif k == "peaking" and k in out and isinstance(v, bool) or k == "mode" and k in out and v in MODES:
                out[k] = v
        return out
    if key == "show":
        return default | {k: v for k, v in value.items() if k in default and isinstance(v, bool)}
    if key == "orient":
        good = len(value) == 2 and type(value[0]) is int and 0 <= value[0] <= 3 and isinstance(value[1], bool)
        return value if good else default
    if key == "cals":
        return {n: c for n, c in value.items()
                if isinstance(c, dict) and number(c.get("mm_per_px")) and c["mm_per_px"] > 0
                and isinstance(c.get("res"), str)
                and all(isinstance(c.get(k) or "", str) for k in ("camera", "camera_name", "note"))}
    known = {"unit": UNITS, "fmt": ("png", "jpg")}.get(key)
    pattern = {"res": r"[1-9]\d{1,4}x[1-9]\d{1,4}", "color": r"#[0-9a-fA-F]{6}"}.get(key)
    if known and value not in known or pattern and not re.fullmatch(pattern, value):
        return default
    return value


def merge_settings(cfg, saved, skip=()):
    """Copy saved values into cfg, but only known keys that still have the right type.

    cfg    the settings dict to fill. It must already hold every key with its default value.
    saved  values from the settings file or from a project. They are not trusted.
    skip   keys to leave alone. A project passes LOCAL_KEYS here.

    cfg is changed in place. A settings file can come from an older version or be edited by
    hand. checked_setting() leaves out what the app cannot use, so such a file cannot break
    the app. "adj" and "show" are dicts themselves. They are merged key by key, so a key that
    a newer version added keeps its default.
    """
    for k, v in saved.items():
        if k in cfg and k not in skip:
            cfg[k] = checked_setting(k, v, cfg[k])


def fps_text(connected, fps, age):
    """Return the text of the frame rate display.

    connected  True while the camera gives frames.
    fps        the measured frame rate, or 0 when the first measurement is not ready.
    age        the time since the newest frame, in seconds. After one second without a frame,
               the measured rate is no longer true, so the display shows 0.
    """
    if not connected:
        return "FPS  --"
    if age > 1:
        return "FPS  0"
    return f"FPS  {fps:.0f}" if fps else "FPS  …"


def safe_name(s):
    """Return s made safe for a file name: other characters become "_", and at most 50 characters stay."""
    return re.sub(r"[^\w\-]+", "_", s).strip("_")[:50]


# ------------------------------------------------------------ worker threads
# The hints of live stitching: state of the Stitcher -> (level, the short hint above the
# picture, the sentence for the status line). The level gives the colour: "go" all is good,
# "wait" the user must wait or slow down, "stop" the position is lost.
STITCH_MAP = 300               # the longer side of the map of the stitched picture, in pixels
STITCH_ANT_SPEED = 10          # the dashed line around the empty areas of the map moves so many pixels in a second
STITCH_HINT_SECS = 0.7            # a hint stays at least this long, so the user can read it
# The hint when the picture has used most of its largest size and the position is known.
STITCH_ALMOST_FULL = ("wait", "Almost full. Finish soon.",
                      "The picture is almost at its largest size. Click Finish stitching soon.")
STITCH_HINTS = {
    stitch_module.OK: ("go", "Good. Move on.", "Slide the part slowly."),
    stitch_module.ADDED: ("go", "Good. Move on.", "Slide the part slowly."),
    stitch_module.TOO_FAST: ("wait", "Too fast. Slow down.", "The part moves too fast. Slide it more slowly."),
    stitch_module.FOCUS: ("wait", "Wait for focus.", "The picture is not sharp yet. Hold the part still."),
    stitch_module.UNSURE: ("wait", "No sure match. Move back a little.",
                           "The new piece does not fit surely. Move back until the view overlaps the map."),
    stitch_module.TURNED: ("wait", "Turned too far. Turn back.",
                           "The view is turned by more than 25 degrees. Turn it back."),
    stitch_module.HEIGHT: ("wait", "Height changed. Go back to it.",
                           "The microscope is much higher or lower than at the start. Go back to the first height."),
    stitch_module.LOST: ("stop", "Position lost. Move back to the map.",
                         "Position lost. Move the part back to an area that is on the map."),
}


class Camera(threading.Thread):
    """Owns the capture device; reconnects by itself after unplugging or a mode change.

    This is the camera thread. Reading a frame can block, so it must not run on the UI thread.
    The thread publishes its results in plain attributes, and the other threads only read them:
        frame      the newest raw frame (BGR), or None before the first one. Each frame is a
                   new array that is never changed afterward, so a reader can keep using it.
        seq        a counter that goes up with each new frame.
        fps        the measured frame rate, or 0 before the first measurement of a connection.
        seen       the time of the newest frame, from time.time().
        connected  True while frames arrive.
        status     a sentence for the status line of the window.
        names      the names of all cameras found at the last connection, for the camera list.
        idents     the camera_id() of each camera in names: USB name -> camera_id(). Of two
                   cameras with one USB name, it holds the first one, as _find() does.
        sizes      all picture sizes of the connected camera, for the resolution list. Empty
                   when they are not known.
        using      the size that this connection asked for, or None before the connection. It
                   differs from res when the camera does not have the wanted size.
        source     (camera_id(), name) of the camera that gave the newest frame, or ("", "")
                   before the first frame. A new camera sets it together with its first frame.
        choices    the names of the cameras that the user can select from, when "Auto" does not
                   know which one is the microscope. Empty in all other cases.
        controls   the controls of the connected camera, see microview/controls.py. A new dict
                   after each change. Empty when there are none or no camera is connected.
                   Without the controls in "dead".
        dead       the names of the controls that the camera lists, but that do not change its
                   picture, see _usable().
        refused    the names of the controls that the camera did not accept at the last change.
    The UI thread also sets microscope, the camera_id() that "Auto" looks for first, and
    saved_controls, the control values to set at each connection: camera_id() -> {name: [value,
    automatic]}. It changes a control with set_controls(). The UI thread also sets tested,
    the results of the picture test: camera_id() -> [names without effect]. The camera thread
    adds to it, and test_again() asks for a new test.
    The UI thread changes the device or resolution with configure(), and stops the thread with
    quit.set(). The thread is a daemon, so a blocked camera driver cannot keep the app alive.
    """

    def __init__(self, device=AUTO, res=RESOLUTIONS[0], microscope=""):
        """Prepare the thread. Call start() to begin.

        device  AUTO, or the name of a camera as list_cameras() gives it.
        res     the wanted resolution as text, for example "1920x1080".
        microscope  the camera_id() that "Auto" looks for first, or "".
        """
        super().__init__(daemon=True)
        self.device, self.res, self.gen = device, res, 0
        self.frame, self.seq, self.fps, self.seen = None, 0, 0.0, 0.0
        self.connected, self.status, self.names = False, "Starting…", []
        self.sizes, self.using, self.idents = [], None, {}
        self.microscope, self.choices = microscope, []
        self.controls, self.refused, self.saved_controls = {}, [], {}
        self.ignored = set()              # controls that the camera has, but that it does not change
        self.dead, self.tested, self.again = [], {}, False
        self.wanted, self.wanted_lock = {}, threading.Lock()      # control changes that wait for this thread
        self.found = self.source = ("", "")        # found: the camera of the present connection
        self.quit = threading.Event()

    def configure(self, device, res):
        """Switch to another camera or resolution. Called on the UI thread.

        The camera thread compares gen with the value it started its connection with. A new
        value makes it close the device and connect again with the new choice.
        """
        self.device, self.res = device, res
        self.gen += 1
        self.using, self.choices = None, []

    def set_controls(self, wanted):
        """Change controls of the camera. Called on the UI thread. wanted: {name: (value, automatic)}.

        The camera thread does the work at the next frame, because a driver can be slow. When
        a slider moves fast, only the newest value of each control is used.
        """
        with self.wanted_lock:
            self.wanted.update(wanted)

    def _write_controls(self, idx):
        """Send the waiting control changes to camera number idx. An error must not stop the picture."""
        with self.wanted_lock:
            wanted, self.wanted = self.wanted, {}
        try:
            now, self.refused, ignored = controls.write(walk_cameras, idx, wanted)
            # Many cameras lock the gain while the exposure is automatic. So give each control
            # a new chance when that setting changes.
            was, new = (c.get("exposure", {}).get("auto") for c in (self.controls, now))
            self.ignored = (self.ignored if was == new else set()) | set(ignored)
            if now:
                self.controls = {k: v for k, v in now.items() if k not in self.dead}
        except Exception:
            log.exception("camera controls")
            self.refused = list(wanted)

    def test_again(self):
        """Test at the next frame again which controls change the picture. Called on the UI thread."""
        self.again = True

    def _usable(self, cap, gen, idx, has):
        """Return (the controls in "has" that change the picture, True when the test read frames). Sets self.dead.

        cap  the open camera. The test of controls.without_effect() needs its pictures.
        gen  the value of self.gen at the start of the connection: the test stops at a change.
        has  the controls of camera number idx, from controls.read().
        The test runs one time for each camera_id() and takes some seconds. In that time
        the window keeps the last picture. A test that was not possible, or an error, keeps
        all controls: it is better to show a slider without effect than to hide a good one.
        """
        ident, used = self.found[0], []
        dead = self.tested.get(ident)
        if not isinstance(dead, list):
            def look():
                """Return the mean colour of the picture now. controls.without_effect() calls this after a change."""
                used.append(1)
                # The camera needs some frames for a change. Then take the mean of 3 frames,
                # of every 8th pixel of every 8th row.
                got = []
                for i in range(CONTROL_SETTLE + 3):
                    ok, f = cap.read()
                    if not ok or f is None or self.quit.is_set() or gen != self.gen:
                        return None
                    if i >= CONTROL_SETTLE:
                        got.append(f[::8, ::8].reshape(-1, 3).mean(0))
                return [float(v) for v in np.mean(got, 0)]
            try:
                dead = controls.without_effect(has, lambda wanted: controls.write(walk_cameras, idx, wanted), look)
            except Exception:
                log.exception("camera controls test")
                dead = None
            if dead is not None:
                self.tested[ident] = dead
                log.info("camera controls of %s without effect on the picture: %s", ident, dead or "none")
        self.dead = [n for n in dead or () if n in has]
        return {k: v for k, v in has.items() if k not in self.dead}, bool(used)

    def _find(self):
        """Return the OpenCV number of the wanted camera, or None when it is not connected.

        With AUTO this is the camera from auto_camera(). Otherwise it is the first camera with
        the chosen name. Also refreshes self.names and self.choices, and puts the identity of
        the camera in self.found.
        """
        cams = list_cameras()
        self.names = [n for n, _ in cams]
        self.idents = {n: camera_id(n, path) for n, path in reversed(cams)}
        auto = self.device == AUTO
        if auto:
            i = auto_camera(cams, self.microscope)
        else:
            i = self.names.index(self.device) if self.device in self.names else None
        if i is not None:
            self.found, self.choices = (camera_id(*cams[i]), cams[i][0]), []
        # Do not ask when the microscope gave a picture before: it is only disconnected now.
        elif auto and self.source[0] not in (self.microscope or MICROSCOPE_ID, MICROSCOPE_ID):
            # ("Camera", "") is a number without a camera, see list_cameras().
            self.choices = list(dict.fromkeys(n for n, path in cams if (n, path) != ("Camera", "")))
        else:
            self.choices = []
        return i

    def run(self):
        """The body of the camera thread: connect, and connect again after each loss, until quit is set.

        An error in one connection is logged and does not end the thread. The wait of 1.5 s
        between tries gives Windows time to release or find the device.
        """
        while not self.quit.is_set():
            try:
                self._session()
            except Exception:
                log.exception("camera")
                self.status = f"Camera error, retrying (details in {paths.LOG_NAME})"
            self.connected = False
            self.quit.wait(1.5)

    def _session(self):
        """Run one connection: open the camera and publish frames until something ends it.

        The function returns when the app closes, configure() asked for another camera or
        resolution, the signal is lost for 3 s, or the picture is stuck for 8 s. It always
        releases the device. run() then starts the next connection.
        """
        self.controls, self.refused, self.ignored, self.dead = {}, [], set(), []
        gen, idx = self.gen, self._find()
        if idx is None:
            self.status = "Microscope not found: plug it in and choose PC Camera on its screen"
            if self.device == AUTO and self.names:
                self.status += ", or select a camera in the Capture tab"
            return
        self.status, self.fps = "Connecting…", 0.0
        # The size list helps the user, but the picture works without it. So an error here
        # must not stop the connection.
        try:
            sizes = camera_sizes(idx)
        except Exception:
            log.exception("camera sizes")
            sizes = []
        res = best_size(self.res, sizes)
        if gen != self.gen:
            return                        # the user chose something else in the meantime
        self.sizes, self.using = sizes, res
        try:
            has = controls.read(walk_cameras, idx)
        except Exception:
            log.exception("camera controls")
            has = {}
        with self.wanted_lock:            # a change for the camera before this one is not for this camera
            self.wanted = {k: v for k, v in controls.saved(self.saved_controls.get(self.found[0])).items() if k in has}
        # DirectShow on Windows, because list_cameras() numbers the cameras the DirectShow way.
        # On Linux and macOS OpenCV picks the backend of the system (V4L2, AVFoundation).
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
        try:
            if not cap.isOpened():
                self.status = "Can't open the camera: is another program using it?"
                return
            # Ask for the MJPG format first, then the size. In an uncompressed format a USB
            # camera usually gives only a low frame rate at a high resolution.
            # The camera can refuse the size. The real size is read from each frame later.
            w, h = map(int, res.split("x"))
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            # good: time of the last frame that was read.  changed: time the picture last changed.
            # t0, n: start time and frame count of the current frame-rate measurement.
            # prev: the sample of the last frame, to detect a stuck picture.
            good = changed = time.time()
            t0, n, prev, set_at, checked = good, 0, None, 0.0, False
            while not self.quit.is_set() and gen == self.gen:
                ok, f = cap.read()
                now = time.time()
                if not ok or f is None:
                    if now - good > 3:
                        self.status = "Signal lost, reconnecting…"
                        return
                    time.sleep(0.02)
                    continue
                good = now
                # Some failures keep delivering the same frame again and again. Compare a
                # sample (every 40th pixel of every 40th row) with the last one. A sample is
                # enough and costs almost no time.
                probe = f[::40, ::40]
                if prev is None or not np.array_equal(probe, prev):
                    changed, prev = now, probe.copy()
                elif now - changed > 8:   # a live sensor always has some noise
                    self.status = "Picture stuck, reconnecting…"
                    return
                # The first frames after opening can be black. Do not show them, for up to 6 s.
                if not self.connected and probe.mean() < 3 and now - t0 < 6:
                    self.status = "Warming up…"
                    continue
                # Before the first frame is shown, and when the user asks: find the controls
                # that change the picture. This reads frames, so start the clocks again.
                if not checked or self.again:
                    if self.again:        # the user asked: the values can be different now
                        try:
                            has = controls.read(walk_cameras, idx)
                        except Exception:
                            log.exception("camera controls")
                    first, checked, self.again = not checked, True, False
                    has, used = self._usable(cap, gen, idx, has)
                    with self.wanted_lock:
                        self.wanted = {k: v for k, v in self.wanted.items() if k in has}
                    if not first:
                        self.controls = has
                    if used:              # this frame is old now
                        good = changed = t0 = time.time()
                        n = 0
                        continue
                if not self.connected:
                    self.controls = has   # together with the first frame, so they belong to this source
                # Set the controls after the first frame: some cameras forget them when the
                # stream starts. Wait a little between changes, so the picture keeps moving.
                if self.wanted and now - set_at > 0.15:
                    self._write_controls(idx)
                    set_at = time.time()
                self.source = self.found
                self.frame, self.seq, self.seen, self.connected = f, self.seq + 1, now, True
                n += 1
                if now - t0 >= 1:
                    self.fps, t0, n = n / (now - t0), now, 0
                self.status = f"Live {f.shape[1]}×{f.shape[0]}  {self.fps:.0f} fps"
        finally:
            cap.release()


class Engine(threading.Thread):
    """Turns raw frames into the displayed picture, and records video.

    This is the engine thread. The image work is too slow for the UI thread, so it runs here
    and the UI thread only shows the newest result.

    Inputs. The UI thread sets them, and this thread only reads them:
        adj           the adjustments dict. The UI thread replaces the whole dict for each
                      change. So this thread always sees a complete set of values.
        orient        (quarter turns, mirrored), see orient().
        still         a picture to show in place of the live camera: a frozen frame, an opened
                      picture or a focus stack. None means live.
        still_adjust  False shows "still" without adjustments. An opened picture already has
                      the adjustments it was saved with.
        cmp_mode, cmp_pos, ref   the Compare tab: mode, slider value and reference picture.
        line_up       True to move and turn the picture until it fits the reference.
        areas         the areas of the reference to check one by one, see analysis.check_areas().
        show_ref      True shows only the reference, while the user marks an area on it.
        overlay       the marks to draw into a recording, from render_overlay().
        version       the UI thread raises it with touch() after it changed an input.
    Outputs. This thread sets them, and the UI thread only reads them:
        oriented   the picture after noise averaging and orientation, before adjustments.
        plain      the picture after adjustments.
        out        the picture to show: plain, combined with the reference when comparing.
        unmoved    like plain, but never lined up with the reference.
        diff       how much the picture differs from the reference, in percent, or None.
        found      a list of (area, analysis.AreaResult) for the areas.
        match      False when the picture does not fit the reference, so nothing was compared.
                   None when there is nothing to line up.
        place      the matrix that gives, for a point in the reference, its place in the picture
                   that is shown. None when the place is not known.
        out_seq    a counter that goes up with each new "out".
        focus      the focus score of the picture.
        hist       three histograms (blue, green, red) with 64 bars each.
    Each output is a new array each time and is never changed afterward.
    Recording: start_rec() and stop_rec() run on the UI thread, _record() on this thread.
    rec_lock guards the video writer between them.
    """

    def __init__(self, camera, on_error):
        """Prepare the thread. Call start() to begin.

        camera    the Camera to take frames from.
        on_error  a function that takes a message. This thread calls it when the image work
                  fails, so it must be safe to call from a thread other than the UI thread.
        """
        super().__init__(daemon=True)
        self.cam, self.on_error = camera, on_error
        self.adj = dict(DEFAULT_ADJ)      # replaced, never modified, by the UI thread
        self.orient = (0, False)
        self.lens, self.lens_cache = 0.0, None     # the lens number, and the remap maps made for it
        self.diff = None                  # how much the picture differs from the reference, in percent
        self.still = None                 # frozen frame or opened picture
        self.still_adjust = True
        self.cmp_mode, self.cmp_pos, self.ref = "Off", 0.5, None
        self.line_up, self.areas, self.show_ref = True, [], False
        self.match, self.place, self.found, self.unmoved = None, None, [], None
        # For check_reference(): (reference, its Aligner), the position, and the time and the
        # input version of the last check.
        self.aligner, self.pos, self.check_t, self.check_v = None, None, 0.0, -1
        self.version = 0
        self.out = self.plain = self.oriented = None
        self.out_seq, self.focus, self.hist = 0, 0.0, None
        self.overlay = None
        self.rec_lock, self.writer = threading.Lock(), None
        self.quit = threading.Event()

    def undistort(self, img):
        """Return a raw camera frame with the lens correction applied. Without correction, img itself.

        The engine corrects live frames. A picture that goes into "still" (a frozen frame, a
        focus stack) must be corrected by the caller with this function, because the engine
        cannot know if a still picture came from the camera or from a file.
        The maps are made once for a frame size and lens number, and kept.
        """
        k = self.lens
        if not k:
            return img
        key = (img.shape[:2], k)
        cache = self.lens_cache
        if cache is None or cache[0] != key:
            cache = self.lens_cache = (key, *analysis.lens_maps(img.shape[1::-1], k))
        return cv2.remap(img, cache[1], cache[2], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def check_reference(self, img, live):
        """Compare the picture with the reference. Returns (picture, valid) to show.

        img   the picture after the adjustments.
        live  True for the live picture. The search for the position then runs only five times a
              second, which keeps the picture fast. The frames between use the last position.

        The picture is moved to fit the reference only while the user compares (a mode other
        than "Off"). In normal use the picture stays as it is, and only the alarm uses the
        position. valid is a mask of the places that both pictures have, or None for all.
        """
        ref = self.ref
        if ref is None or ref.shape != img.shape:
            self.diff, self.found, self.match, self.place, self.pos = None, [], None, None, None
            return img, None
        now, line_up, areas = time.time(), self.line_up, self.areas
        fresh = self.aligner is None or self.aligner[0] is not ref
        if fresh:                         # the reference is new
            self.aligner = (ref, align.Aligner(ref))
        due = not live or fresh or now - self.check_t > 0.2 or self.version != self.check_v
        if due:
            self.check_t, self.check_v = now, self.version
            self.pos = self.aligner[1].find(img) if line_up else None
            self.match = self.pos is not None if line_up else None
            if self.match is False:
                self.diff = self.place = None
                self.found = [(a, analysis.AreaResult(None, False, "not checked")) for a in areas]
        if self.match is False:
            return img, None
        moved, valid, comparing = img, None, self.cmp_mode != "Off"
        if self.pos is not None and (due or comparing):
            moved, valid = align.warp(img, self.pos), align.inside(self.pos, ref.shape)
        if due:
            self.diff = analysis.difference(moved, ref, valid=valid)[0]
            self.found = list(zip(areas, analysis.check_areas(moved, ref, areas, valid)))
        self.place = self.pos if self.pos is not None and not comparing else np.eye(2, 3)
        return (moved, valid) if comparing else (img, None)

    def touch(self):
        """Tell the engine that an input changed, so it makes the picture again. Called on the UI thread."""
        self.version += 1

    def run(self):
        """The body of the engine thread: make a new picture whenever the frame or an input changed.

        "key" describes everything the picture depends on: the source frame, the frame
        counter of the camera, the input version, and the phase of the Blink compare mode.
        When the key is the same as last time, there is nothing to do, and the thread sleeps
        for a moment. So a frozen picture costs almost no processor time.

        An error is logged and reported once through on_error, not for every frame. The
        thread keeps running, because the next frame or setting can work again.
        """
        # last: the key of the last picture made.  avg: the running average for noise averaging.
        # failed: True while errors repeat, so the user gets one message only.
        last, avg, failed = None, None, False
        while not self.quit.is_set():
            still = self.still
            raw = still if still is not None else self.cam.frame
            blink = int(time.time() * 2) if self.cmp_mode == "Blink" else 0
            key = (id(raw), self.cam.seq if still is None else -1, self.version, blink)
            try:
                if raw is None or key == last:
                    time.sleep(0.005)
                else:
                    # new: the source frame itself changed, not only a setting.
                    new = last is None or key[:2] != last[:2]
                    last = key
                    p = self.adj
                    # Noise averaging, for the live picture only. Each new frame goes into a
                    # running average: a higher setting gives the new frame less weight, so
                    # the noise goes down and movement smears. A changed setting on the same
                    # frame must not add that frame a second time, hence the test of "new".
                    # The average starts again when the frame size changes or averaging is off.
                    if still is None and p["denoise"] > 0:
                        if avg is None or avg.shape != raw.shape:
                            avg = raw.astype(np.float32)
                        elif new:
                            cv2.accumulateWeighted(raw, avg, 1 - p["denoise"])
                        raw = cv2.convertScaleAbs(avg)
                    elif still is None:
                        avg = None
                    if still is None:
                        raw = self.undistort(raw)
                    # The fixed order of the stages: orientation, adjustments, compare. The focus
                    # score comes from the picture before adjustments, so sharpening or contrast
                    # cannot fake a better focus. The histogram reads every 4th pixel only.
                    img = orient(raw, *self.orient)
                    self.oriented = img
                    self.unmoved = adjust(img, p) if still is None or self.still_adjust else img
                    plain, valid = self.check_reference(self.unmoved, still is None)
                    self.plain = plain
                    self.focus = focus_score(img)
                    few = np.ascontiguousarray(self.plain[::4, ::4])      # one copy, not one for each colour
                    self.hist = [cv2.calcHist([few], [c], None, [64], [0, 256]).ravel()
                                 for c in range(3)]
                    ref = self.ref
                    if self.show_ref and ref is not None and ref.shape == plain.shape:
                        self.out, self.place = ref, np.eye(2, 3)
                    else:
                        self.out = compare(plain, ref, self.cmp_mode, self.cmp_pos, valid)
                    self.out_seq += 1
                self._record()
                failed = False
            except Exception as e:
                log.exception("processing")
                if not failed:
                    self.on_error(f"Image processing problem: {e}")
                failed = True
                time.sleep(0.2)

    def start_rec(self, path):
        """Start recording the shown picture to the video file path (mp4). Called on the UI thread.

        The video gets the size the picture has now. Raises RuntimeError with a message for
        the user when there is no picture yet or the file cannot be created.
        """
        with self.rec_lock:
            if self.out is None:
                raise RuntimeError("No picture to record yet.")
            h, w = self.out.shape[:2]
            wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), REC_FPS, (w, h))
            if not wr.isOpened():
                raise RuntimeError("Could not create the video file.")
            self.rec_size, self.rec_t0, self.rec_n, self.writer = (w, h), time.time(), 0, wr

    def _record(self):
        """Write the frames that are due to the video file. Called on the engine thread in every loop.

        A video file has a fixed frame rate (REC_FPS), but the engine makes pictures at its own
        changing rate. So this function works by the clock: "due" is the number of frames the
        video must hold by now. It writes the current picture, with the marks drawn in, as
        often as needed to reach that number. It does nothing while recording is off.
        """
        with self.rec_lock:
            if self.writer is None or self.out is None:
                return
            due = int((time.time() - self.rec_t0) * REC_FPS) + 1
            if due <= self.rec_n:
                return
            img = burn(self.out, self.overlay)
            if (img.shape[1], img.shape[0]) != self.rec_size:
                img = cv2.resize(img, self.rec_size)
            while self.rec_n < due:       # repeat frames so playback runs at real speed
                self.writer.write(img)
                self.rec_n += 1

    def stop_rec(self):
        """Stop recording and finish the video file. Does nothing when no recording runs. UI thread."""
        with self.rec_lock:
            if self.writer is not None:
                self.writer.release()
                self.writer = None


# ------------------------------------------------------------ user interface
# The colours of the window. The names and their meaning are in microview/themes.py (ROLES).
# These are the values of the default theme. use_theme() sets them again for another theme.
# The colour of the guides (scale bar, crosshair, grid). It is drawn into saved pictures,
# so it is the same in every theme.
GUIDE_COLOUR, GRID_COLOUR = "#35c2a1", "#5f7f8f"
LABEL_BACK = "#101418"                    # behind the text of a mark on the canvas, so it can be read on any picture
FLASH = "#ffffff"                         # the canvas for a moment after a snapshot
HALF_SHARP = "#d9a441"                    # the focus meter between sharp (ACC) and not sharp (DANGER)
HIST_COLOURS = "#4b8dff", "#49c96d", "#ff6161"      # the lines of the histogram: blue, green, red
(BG, PANEL, FIELD, STAGE, EDGE, FG, DIM, OFF, ACC, BTN, BTN_HOVER, SLIDER, GO, GO_HOVER, GO_TEXT,
 DANGER, DANGER_HOVER, DANGER_TEXT, WARN, MENU) = themes.THEMES[themes.DEFAULT][2]


def use_theme(name):
    """Make the colours of a theme the colours of the app. name is a theme name or themes.FOLLOW.

    The window code reads the colour names of this module each time it makes a widget.
    So this function only gives the names new values, here and for the cards of the help
    module. Widgets that exist keep their colours: App.set_theme() builds the window again.
    """
    c = themes.colours(name)
    globals().update(c)
    h = help_module
    h.CARD, h.EDGE, h.FG, h.DIM, h.ACC = c["PANEL"], c["ACC"], c["FG"], c["DIM"], c["ACC"]
    h.GO, h.GO_TEXT = c["GO"], c["GO_TEXT"]
    h.NOW = help_module.YELLOW if themes.is_dark(name) else c["ACC"]


# The mouse tools of the Measure tab. Each name except "Pan" is also the "type" of a mark.
TOOLS = ["Pan", "Distance", "Rectangle", "Circle", "Angle", "Area", "Arrow", "Note"]
# The text of the "Keyboard shortcuts" window (Help menu). It is shown to the user as it is.
HELP = """Mouse
  Wheel: zoom        Right or middle drag: pan
  Shift while drawing a line: keep it straight (45° steps)
  Area: click the corners, then double-click or press Enter

Keys
  S  snapshot            V  start / stop video
  Space  freeze          L  back to live
  F  fit to window       1  actual size       + / -  zoom
  R  rotate              H  mirror
  D  distance tool       P  pan tool
  G  grid                C  crosshair         K  focus peaking
  Ctrl+Z  undo last mark        Delete  clear marks
  Ctrl+O  open a picture        F11  full screen
  Esc  cancel drawing / leave full screen
  F1  help for whatever the mouse is over or the tool in use

Measuring
  Calibrate first: Measure tab > Calibrate, then drag along a
  ruler and type the length (fractions like 1/8 work).
  No ruler? Measure tab > Print calibration grid.
  Calibration only holds for the same zoom, focus height and
  resolution, so save one per setup you use.

Projects
  Project > New project keeps settings, pictures and videos
  in one file. The open project comes back at the next start.
  Click the green badge to manage the files in it.

Where your files are
  Project > File locations shows the folders for captures,
  projects, settings and the log. You can change each one.

Themes
  Project > Theme changes the colours of the app. "Follow
  Windows" uses the light or dark setting of Windows."""


class App:
    """The main window and everything the user does in it.

    All methods run on the UI thread, unless their docstring says something else. The small
    functions named "work" inside some methods are the exception: background() runs them on
    the file-work thread (self.io). They must not touch widgets.

    The most important attributes:
        cfg       the settings in use, a dict. See load_settings() for the keys.
        cam, eng  the Camera thread and the Engine thread.
        io        a pool with one thread for file work. One thread means the jobs run in the
                  order they were given, so a "save" always ends before a later "read".
        uiq       functions that worker threads want to run on the UI thread. tick() runs them.
        marks     the marks on the picture in view, each a dict as primitives() describes.
        draft     the mark that is being drawn now, or None.
        special   a one-time mouse job that goes before the chosen tool: "calibrate", "white" or None.
        review    the name of the opened picture or focus stack in view, or None for the camera
                  picture (live or frozen). While a picture is in review, live_marks and
                  live_orient keep the marks and orientation of the camera picture.
        scale, ox, oy   the view: screen pixels per image pixel, and the canvas position of
                  the top left corner of the picture. See to_img() and to_cv().
        fit       True keeps the whole picture fitted in the window.
        dirty     True asks tick() to draw the canvas again.
        project   the open Project, or None.
        base_cfg  while a project is open: the settings of this computer as they were before
                  the project was opened. See open_project() and save_settings().
        files_win the open ProjectFiles window, or None.
        helper    the Help object: tooltips, tour and Help menu.
    """

    def __init__(self, root, camera=None, only=None):
        """Build the window, start the worker threads and open the last project again.

        root    the Tk root window.
        camera  a Camera object to use. Without it the app makes one from the settings.
        only    the single.OneWindow of this program, from main(). A second start asks through it.
        """
        self.root = root
        self.only = only or single.OneWindow(SETTINGS_FILE.parent)
        self.cfg = self.load_settings()
        self.uiq = queue.Queue()
        self.io = ThreadPoolExecutor(1)
        self.cam = camera or Camera(self.cfg["device"], self.cfg["res"], self.cfg["microscope"])
        self.cfg["controls"] = {k: v for k, v in self.cfg["controls"].items() if isinstance(v, dict)}
        self.cam.saved_controls = self.cfg["controls"]
        self.cfg["no_effect"] = {k: v for k, v in self.cfg["no_effect"].items() if isinstance(v, list)}
        self.cam.tested = self.cfg["no_effect"]
        self.controls_win = None          # the open window for the camera controls, see CameraControls
        self.chosen = self.cfg["device"]  # the camera that the user of this computer selected, see remember_camera()
        self.eng = Engine(self.cam, lambda m: self.uiq.put(lambda: self.say(m, True)))
        self.eng.adj = dict(self.cfg["adj"])
        self.eng.orient = tuple(self.cfg["orient"])
        self.eng.lens = float(self.cfg["lens"])
        self.height = None                # (depth, frames) of the last focus stack, for the height map
        self.marks, self.live_marks = [], []
        self.draft = self.review = None
        self.review_mmpp = None
        self.frozen_ident = ("", "")      # the camera that took the frozen frame
        self.cal_seen = None              # the calibration problem that the user was told about last
        self.scale, self.ox, self.oy, self.fit = 1.0, 0.0, 0.0, True
        self.shown_seq, self.dirty, self.photo = -1, True, None
        self.pan_from, self.cursor = None, None
        self.special = None               # "calibrate" / "white" one-shot tools
        self.focus_peak = 1.0
        self.lapse = self.stack = None
        self.watch = self.watch_key = None    # the running watch.Watch, and the camera and picture size it looks at
        self.watch_next = 0.0             # the time of its next look
        self.stitch = None                # the running live stitching, see toggle_stitch()
        self.joining = None               # while the app joins the pieces at the finish: the text for the user
        self.timer_left, self.rec_path = 0, None
        self.msg_until, self.closing, self.is_full = 0, False, False
        self.thumbs = []
        self.project = self.base_cfg = self.files_win = self.log_win = None
        self.user = actionlog.user_name()     # the signed-in user, for the project log
        self.log_new = self.log_failed = False      # see write_log()
        self.log_seen = self.log_last = None  # the settings in the log, and those of the last look, see log_settings()
        self.log_t = 0.0                  # the time of that last look
        self.sync_busy, self.sync_t = False, 0.0
        self.small = {}                   # the small pictures of the gallery. Only the file-work thread uses it.
        self.discard = False              # True while closing a project without saving its settings
        self.unsaved, self.unsaved_t = False, 0.0     # what the badge shows, and when it was last checked
        self.new_release = None           # the newer release that GitHub has, see check_update()
        self.update_busy = False          # True while a check, a download or an update runs
        # The help module draws its animations with the real image and measuring functions of
        # this file. It cannot import this file (a .pyw is the start script, not a module), so
        # it gets all names of this file as one object.
        use_theme(self.cfg["theme"])
        self.helper = Help(self, types.SimpleNamespace(**globals()))
        self.build()
        self.cam.start()
        self.eng.start()
        self.show_project()
        # Take the saved project path out of the settings first. open_project() puts it back
        # only when the project really opens. So a project that is gone is not tried again
        # at every start.
        last, self.cfg["project"] = self.cfg["project"], ""
        if last:                          # the project that was open last time comes back by itself
            self.open_project(last, launch=True)
        else:
            self.refresh_gallery()
        self.tick()
        if not self.cfg["toured"]:
            root.after(1500, self.helper.start)
        if self.cfg["update_check"]:      # after the window is up, so a slow network delays nothing
            root.after(4000, self.check_update)

    # ---- settings
    def load_settings(self):
        """Return the settings: the defaults, with the values from the settings file over them.

        A missing file is normal at the first start. A damaged file is logged and the
        defaults are used. The keys:
            device, res   the camera and the resolution
            adj           the image adjustments, see DEFAULT_ADJ
            orient        [quarter turns, mirrored]
            unit          the unit for sizes, a key of UNITS
            cals          the saved calibrations: name -> {"mm_per_px": ..., "res": ...,
                          "camera": the camera_id(), "camera_name": ..., "note": ...}.
                          Version 1.5.0 and older saved only the first two.
            cal           the name of the calibration in use, or ""
            folder        the capture folder. While a project is open: its work folder.
            fmt           the snapshot format, "png" or "jpg"
            burn, clean   draw the marks into saved pictures; also save a copy without marks
            show          which guides are on: grid, cross, bar
            color         the colour of new marks
            geometry      the size and the position of the window
            tips          show the picture tips
            toured        the tour has run once
            project       the path of the open project, or ""
            recent        the paths of the last projects, newest first
            update_check  ask GitHub for a newer version at each start
            microscope    the camera_id() that "Auto" looks for first, or "", see remember_camera()
            controls      the camera controls that the user set: camera_id() -> {name: [value, automatic]}
            camera_names  the names that the user gave to cameras: camera_id() -> {"name": ..., "usb": the USB name}.
                          "device" always holds the USB name, so a new name does not change the camera in use.
            no_effect     the controls that do not change the picture: camera_id() -> [names], see Camera._usable().
                          The older setting "control_test" can hold wrong results, so the app ignores it (#21).
            line_up       move and turn the picture to fit the reference (Compare tab)
            search_engine the web page that "Search the web" opens, a key of websearch.ENGINES
            watch_limit   how much of the picture must change for a snapshot, in percent (Capture tab)
        """
        cfg = dict(device=AUTO, res=RESOLUTIONS[0], adj=dict(DEFAULT_ADJ), orient=[0, False], unit="mm",
                   cals={}, cal="", folder=str(paths.default_captures()), projects=str(paths.default_projects()),
                   fmt="png", burn=True, clean=False,
                   show=dict(grid=False, cross=False, bar=True), color=themes.MARKS[0], geometry="1360x860",
                   tips=True, toured=False, project="", recent=[], theme=themes.DEFAULT,
                   snap=False, lens=0.0, alarm=2.0, update_check=True, microscope="", line_up=True,
                   controls={}, camera_names={}, no_effect={}, search_engine=websearch.DEFAULT,
                   watch_limit=5.0)
        try:
            merge_settings(cfg, json.loads(SETTINGS_FILE.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            log.exception("settings unreadable, using defaults")
        return cfg

    def save_settings(self):
        """Write the settings to the settings file, and to the open project when there is one.

        Call sync_cfg() first when the controls of the Measure and Capture tabs can have changed.

        Without a project, the settings file gets all of self.cfg.

        With a project open, the settings have two homes:
        - The project gets every setting that is not in LOCAL_KEYS: adjustments, calibrations,
          unit and so on. These travel with the project file to another computer.
        - The settings file gets base_cfg, the settings this computer had before the project
          was opened, so they come back when the project closes. Over these go the current
          values of the LOCAL_KEYS (window size, tour seen, open project, recent projects).
          "folder" is the exception: it now points to the work folder of the project, so the
          file keeps the capture folder from base_cfg.

        The file is written under a temporary name and then renamed. A crash during the write
        then leaves the old file whole.
        """
        # Keep the size of the normal window. A maximized or full-screen window reports a
        # size that is not wanted at the next start.
        self.cfg["geometry"] = self.root.geometry() if self.root.state() == "normal" else self.cfg["geometry"]
        self.cfg["adj"] = self.eng.adj
        # An opened picture is always shown without rotation. The orientation to save is the
        # one of the camera picture, which is kept in live_orient during a review.
        if self.review is None:
            self.cfg["orient"] = list(self.eng.orient)
        else:
            self.cfg["orient"] = list(self.live_orient)
        out = self.cfg
        if self.project:                  # the project keeps the settings; this computer keeps its own as they were
            try:
                if not self.discard:      # the user chose to close without saving
                    self.project.settings = {k: v for k, v in self.cfg.items() if k not in LOCAL_KEYS}
                    self.unsaved_t = 0.0  # check the badge again at once
            except sqlite3.Error:
                log.exception("could not save settings in the project")
            out = {**self.base_cfg, **{k: self.cfg[k] for k in LOCAL_KEYS if k != "folder"}}
        try:
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, SETTINGS_FILE)
        except OSError:
            log.exception("could not save settings")

    # ---- layout
    def build(self):
        """Create all widgets of the main window and connect the mouse and the keys.

        The stages, in order: the colours and styles, the top bar with its buttons, the status
        line and the gallery at the bottom, the panel with the five tabs on the right, the
        canvas with the picture in the space that is left, and last the mouse and key bindings.
        The order of the pack() calls matters. Tk gives space to the widgets in that order, so
        the canvas comes last and gets what the others leave.
        """
        r = self.root
        r.title("Micro View")
        # The saved position can be on a monitor that is no longer connected. fit_geometry()
        # then moves the window to the main screen.
        r.geometry(paths.fit_geometry(self.cfg["geometry"], paths.screens(r)))
        r.minsize(980, 640)
        r.configure(bg=BG)
        # Each window and dialog gets a title bar in the colours of the theme when it shows.
        r.after(50, lambda: themes.title_bar(r, self.cfg["theme"]))
        r.bind_class("Toplevel", "<Map>", lambda e: themes.title_bar(e.widget, self.cfg["theme"])
                     if isinstance(e.widget, tk.Toplevel) else None)
        # ---- colours and styles: a dark theme on top of the "clam" theme, which lets every
        # colour be set. The named styles are Go (green), Rec (red), Dim (grey text), Head (titles).
        st = ttk.Style(r)
        st.theme_use("clam")
        st.configure(".", background=PANEL, foreground=FG, fieldbackground=FIELD, bordercolor=EDGE,
                     lightcolor=PANEL, darkcolor=PANEL, troughcolor=FIELD, arrowcolor=FG,
                     insertcolor=FG, font=("Segoe UI", 9))
        st.configure("TButton", background=BTN, padding=(9, 4), width=0)
        st.map("TButton", background=[("active", BTN_HOVER), ("disabled", PANEL)],
               foreground=[("disabled", OFF)])
        st.configure("TScale", background=SLIDER)
        st.map("TScale", background=[("active", ACC)])
        st.configure("Go.TButton", background=GO, foreground=GO_TEXT)
        st.map("Go.TButton", background=[("active", GO_HOVER)])
        st.configure("Rec.TButton", background=DANGER, foreground=DANGER_TEXT)
        st.map("Rec.TButton", background=[("active", DANGER_HOVER)])
        st.configure("Toolbutton", padding=(8, 5), background=BTN)
        st.map("Toolbutton", background=[("selected", GO), ("active", BTN_HOVER)],
               foreground=[("selected", GO_TEXT)])
        for w in ("TCheckbutton", "TCombobox"):
            st.map(w, background=[("active", PANEL)], fieldbackground=[("readonly", FIELD)],
                   foreground=[("readonly", FG)], indicatorcolor=[("selected", ACC)])
        st.configure("TNotebook.Tab", padding=(9, 5), background=BG, lightcolor=PANEL, bordercolor=EDGE)
        st.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", ACC)])
        st.configure("Dim.TLabel", foreground=DIM)
        st.configure("Head.TLabel", foreground=ACC, font=("Segoe UI Semibold", 10))
        st.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=FG, bordercolor=EDGE,
                     rowheight=int(22 * max(1.0, r.winfo_fpixels("1i") / 96)))
        st.map("Treeview", background=[("selected", GO)], foreground=[("selected", GO_TEXT)])
        st.configure("TScrollbar", background=BTN, troughcolor=FIELD, bordercolor=EDGE, arrowcolor=FG)
        st.map("TScrollbar", background=[("active", BTN_HOVER)])
        st.configure("Treeview.Heading", background=BTN, foreground=FG, padding=(6, 3))
        st.map("Treeview.Heading", background=[("active", BTN_HOVER)])
        r.option_add("*TCombobox*Listbox.background", FIELD)
        r.option_add("*TCombobox*Listbox.foreground", FG)

        # ---- top bar: project button and badge, capture buttons, view buttons, focus meter
        self.bar = ttk.Frame(r, padding=5)
        self.bar.pack(fill="x")
        self.proj_btn = self.button(self.bar, "Project", self.project_menu)
        self.proj_btn.pack(side="left", padx=(2, 8))
        self.proj_lbl = tk.Label(self.bar, cursor="hand2", font=("Segoe UI Semibold", 9), padx=10, pady=3)
        self.proj_lbl.pack(side="right", padx=4)          # packed early, so a narrow window never hides it
        self.proj_lbl.bind("<Button-1>", lambda e: self.project_files() if self.project else self.project_menu())
        self.helper.tip(self.proj_lbl, "project_badge")
        # The update button. Its text changes, so it has a tip key of its own ("update").
        self.upd_btn = ttk.Button(self.bar, command=self.update_click, takefocus=0)
        self.upd_btn.pack(side="right", padx=4)           # also packed early, like the badge
        self.helper.tip(self.upd_btn, "update")
        self.show_update()
        self.button(self.bar, "Snapshot", self.snap, "Go.TButton").pack(side="left", padx=2)
        self.rec_btn = self.button(self.bar, "Record", self.toggle_rec)
        self.rec_btn.pack(side="left", padx=2)
        self.freeze_btn = self.button(self.bar, "Freeze", self.toggle_freeze)
        self.freeze_btn.pack(side="left", padx=2)
        for t, f in (("Open…", self.open_dialog), ("Fit", self.set_fit), ("1:1", lambda: self.zoom_to(1)),
                     ("Rotate", lambda: self.turn("R")), ("Mirror", lambda: self.turn("H")),
                     ("Flip", lambda: self.turn("V")), ("Full screen", self.fullscreen),
                     ("Tour", self.helper.start), ("Help", self.helper.menu)):
            self.button(self.bar, t, f).pack(side="left", padx=2)
        c = self.check(self.bar, "Picture tips", self.helper.tips_on,
                       lambda: self.cfg.update(tips=self.helper.tips_on.get()))
        c.pack_configure(side="left", padx=(8, 0), anchor="center")
        ttk.Label(self.bar, text="Focus").pack(side="left", padx=(14, 4))
        self.focus_cv = tk.Canvas(self.bar, width=150, height=14, bg=FIELD, highlightthickness=0)
        self.focus_cv.pack(side="left")
        self.helper.tip(self.focus_cv, "focus_meter")
        self.focus_cv.bind("<Button-1>", lambda e: setattr(self, "focus_peak", 1.0))

        # ---- bottom: the status line, and above it the gallery with a fixed height
        # The frame rate has its own label, so a message in the status line does not hide it.
        # It is packed first, so a long message is cut off and not the frame rate.
        # fullscreen() hides and shows the frame as a whole, so both labels keep their places.
        line = self.status_line = ttk.Frame(r)
        line.pack(side="bottom", fill="x")
        self.fps_lbl = ttk.Label(line, padding=(8, 4), width=9, anchor="e")
        self.fps_lbl.pack(side="right")
        self.helper.tip(self.fps_lbl, "fps")
        self.status = ttk.Label(line, padding=(8, 4), anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.gal = tk.Frame(r, bg=BG, height=84)
        self.gal.pack(side="bottom", fill="x")
        self.gal.pack_propagate(False)
        self.helper.tip(self.gal, "gallery")

        # ---- right: the panel with the tabs. Then the canvas, which holds one image item for
        # the picture. The marks are canvas items with the tag "ov" on top of it (see render).
        self.side = ttk.Notebook(r, width=330)
        self.side.pack(side="right", fill="y")
        self.cv = tk.Canvas(r, bg=STAGE, highlightthickness=0, cursor="crosshair")
        self.cv.pack(fill="both", expand=True)
        self.img_item = self.cv.create_image(0, 0, anchor="nw")
        self.ask_box = tk.Frame(r, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=ACC)
        self.asked = []                   # the cameras that the question shows, see ask_camera()
        for name, fn in (("Image", self.tab_image), ("Measure", self.tab_measure), ("Capture", self.tab_capture),
                         ("Inspect", self.tab_inspect), ("Compare", self.tab_compare)):
            f = ttk.Frame(self.side, padding=10)
            self.side.add(f, text=name)
            fn(f)

        # ---- mouse: the left button works with the chosen tool. The middle and the right
        # button always move the picture.
        c = self.cv
        c.bind("<Configure>", lambda e: self.mark_dirty())
        c.bind("<MouseWheel>", self.on_wheel)
        c.bind("<Button-4>", lambda e: self.on_wheel(e, 1))       # Linux sends the wheel as buttons 4 and 5
        c.bind("<Button-5>", lambda e: self.on_wheel(e, -1))
        c.bind("<Button-1>", self.on_down)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_up)
        c.bind("<Double-Button-1>", self.on_double)
        c.bind("<Motion>", self.on_move)
        for b in (2, 3):
            c.bind(f"<Button-{b}>", self.pan_start)
            c.bind(f"<B{b}-Motion>", self.pan_move)
            c.bind(f"<ButtonRelease-{b}>", lambda e: setattr(self, "pan_from", None))
        # ---- keys: all go through on_key(), which decides if the key is a shortcut right now.
        # The Left and Right keys move through the tour.
        keys = {"s": self.snap, "v": self.toggle_rec, "<space>": self.toggle_freeze, "l": self.go_live,
                "f": self.set_fit, "1": lambda: self.zoom_to(1), "+": lambda: self.zoom_by(1.25),
                "=": lambda: self.zoom_by(1.25), "-": lambda: self.zoom_by(0.8), "r": lambda: self.turn("R"),
                "h": lambda: self.turn("H"), "d": lambda: self.tool.set("Distance"),
                "p": lambda: self.tool.set("Pan"), "g": lambda: self.flip_show("grid"),
                "c": lambda: self.flip_show("cross"), "k": self.flip_peaking, "<Delete>": self.clear_marks,
                "<Return>": self.finish_area, "<Control-z>": self.undo, "<Control-o>": self.open_dialog,
                "<F11>": self.fullscreen, "<Escape>": self.escape,
                "<F1>": self.helper.f1, "<Right>": lambda: self.helper.go(1),
                "<Left>": lambda: self.helper.go(-1)}
        for k, f in keys.items():
            r.bind(k, lambda e, k=k, f=f: self.on_key(e, k, f))
        r.protocol("WM_DELETE_WINDOW", self.close)

    def button(self, parent, text, cmd, style="TButton"):
        """Return a new button. It is not placed yet: the caller packs it.

        The text of the button is also its key for the tooltip (TIPS in microview/help.py)
        and for the tour. takefocus=0 keeps the keyboard focus away from the button, so the
        one-key shortcuts keep working after a click.
        """
        b = ttk.Button(parent, text=text, command=cmd, style=style, takefocus=0)
        self.helper.tip(b, text)
        return b

    def check(self, parent, text, var, cmd=None):
        """Make a check box for the Tk variable var, pack it at the left, and return it.

        cmd runs after each click. The text is also the key for the tooltip.
        """
        c = ttk.Checkbutton(parent, text=text, variable=var, command=cmd, takefocus=0)
        c.pack(anchor="w", pady=1)
        self.helper.tip(c, text)
        return c

    def head(self, parent, text):
        """Add a section title to a tab."""
        ttk.Label(parent, text=text, style="Head.TLabel").pack(anchor="w", pady=(10, 3))

    def combo(self, parent, var, values, cmd=None, tip="", **kw):
        """Return a new drop-down list for the Tk variable var. The caller packs it.

        cmd  runs after the user picked a value.
        tip  the key of the tooltip.
        kw   extra options for the Combobox, for example width.
        """
        c = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", takefocus=0, **kw)

        def picked(_):
            """After a pick: remove the text highlight and give the keys back to the picture."""
            c.selection_clear()
            self.cv.focus_set()
            if cmd:
                cmd()
        c.bind("<<ComboboxSelected>>", picked)
        self.helper.tip(c, tip)
        return c

    def row(self, parent, *buttons):
        """Add a row of buttons of equal width. Each button is given as (text, command). Returns the row frame."""
        f = ttk.Frame(parent)
        f.pack(fill="x", pady=2)
        for t, cmd in buttons:
            self.button(f, t, cmd).pack(side="left", fill="x", expand=True, padx=1)
        return f

    def tab_image(self, f):
        """Fill the Image tab in the frame f: adjustment sliders, white balance, view mode, histogram.

        self.sliders maps the key of each adjustment to its slider, so reset_adj() and
        apply_cfg() can set all sliders in one loop.
        """
        self.sliders = {}
        for key, label in (("brightness", "Brightness"), ("contrast", "Contrast"), ("gamma", "Gamma"),
                           ("saturation", "Colour"), ("sharpen", "Sharpen"), ("clahe", "Local contrast"),
                           ("denoise", "Noise averaging")):
            self.slider(f, key, label, *ADJ_RANGES[key])
        self.head(f, "White balance")
        self.row(f, ("Auto", self.auto_white), ("Pick white…", lambda: self.arm("white")),
                 ("Reset", lambda: self.set_adj("wb", [1.0, 1.0, 1.0])))
        self.head(f, "View")
        self.mode = tk.StringVar(value=self.eng.adj["mode"])
        self.combo(f, self.mode, MODES, lambda: self.set_adj("mode", self.mode.get()), "view_mode").pack(fill="x")
        self.peaking = tk.BooleanVar(value=self.eng.adj["peaking"])
        self.check(f, "Focus peaking (sharp edges in red)", self.peaking,
                   lambda: self.set_adj("peaking", self.peaking.get()))
        self.slider(f, "peak_level", "Peaking threshold", *ADJ_RANGES["peak_level"])
        self.adj_opened = tk.BooleanVar(value=False)
        self.check(f, "Also adjust opened pictures", self.adj_opened, self.sync_still)
        self.row(f, ("Reset all adjustments", self.reset_adj))
        self.hist_cv = tk.Canvas(f, height=80, bg=FIELD, highlightthickness=0)
        self.hist_cv.pack(fill="x", pady=(8, 0))
        self.helper.tip(self.hist_cv, "histogram")

    def slider(self, f, key, label, lo, hi):
        """Add one slider with its name and its value above it.

        key     the key of the adjustment in Engine.adj and in DEFAULT_ADJ.
        lo, hi  the two ends of the slider.

        Moving the slider changes the adjustment at once. A double-click sets the default
        value. Setting the slider from code (s.set) runs the same "moved" function, so the
        number and the picture always follow the slider.
        """
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text=label).pack(side="left")
        val = ttk.Label(top, style="Dim.TLabel")
        val.pack(side="right")

        def moved(v):
            """Show the new value and send it to the engine. Tk gives the value as text."""
            val.config(text=f"{float(v):.2f}")
            self.set_adj(key, float(v))
        s = ttk.Scale(f, from_=lo, to=hi, value=self.eng.adj[key], command=moved, takefocus=0)
        s.pack(fill="x", pady=(0, 3))
        val.config(text=f"{self.eng.adj[key]:.2f}")
        s.bind("<Double-Button-1>", lambda e: s.set(DEFAULT_ADJ[key]))
        self.sliders[key] = s
        self.helper.tip(s, key)
        for w in top.winfo_children():
            self.helper.tip(w, key, register=False)

    def tab_measure(self, f):
        """Fill the Measure tab in the frame f: tools, mark colour, calibration, unit and guides."""
        self.head(f, "Tool")
        self.tool = tk.StringVar(value="Pan")
        g = ttk.Frame(f)
        g.pack(fill="x")
        for i, t in enumerate(TOOLS):
            b = ttk.Radiobutton(g, text=t, value=t, variable=self.tool, style="Toolbutton", takefocus=0,
                                command=self.cancel)
            b.grid(row=i // 4, column=i % 4, sticky="ew", padx=1, pady=1)
            self.helper.tip(b, t)
        for i in range(4):
            g.columnconfigure(i, weight=1)
        self.row(f, ("Undo", self.undo), ("Clear marks", self.clear_marks), ("Copy values", self.copy_values))
        self.color = tk.StringVar(value=self.cfg["color"])
        cf = ttk.Frame(f)
        cf.pack(anchor="w", pady=4)
        for col in themes.MARKS:
            b = tk.Radiobutton(cf, bg=col, activebackground=col, selectcolor=col, indicatoron=False, width=3,
                               value=col, variable=self.color, bd=3, takefocus=0)
            b.pack(side="left", padx=2)
            self.helper.tip(b, "colours")
        self.snap_var = tk.BooleanVar(value=self.cfg["snap"])
        self.check(f, "Snap to edges", self.snap_var)
        tf = ttk.Frame(f)
        tf.pack(anchor="w", pady=2)
        self.nominal, self.tol = tk.StringVar(), tk.StringVar()
        ttk.Label(tf, text="Nominal ").pack(side="left")
        e = ttk.Entry(tf, textvariable=self.nominal, width=8)
        e.pack(side="left")
        self.helper.tip(e, "nominal")
        ttk.Label(tf, text="  ±  ").pack(side="left")
        e = ttk.Entry(tf, textvariable=self.tol, width=7)
        e.pack(side="left")
        self.helper.tip(e, "tolerance")
        self.row(f, ("Count objects", self.count_objects), ("Save marks…", self.save_template),
                 ("Load marks…", self.load_template))
        self.head(f, "Calibration")
        self.cal = tk.StringVar(value=self.cfg["cal"])
        self.cal_box = self.combo(f, self.cal, ["", *self.cfg["cals"]], self.mark_dirty, "cal_list")
        self.cal_box.pack(fill="x")
        self.cal_row = self.row(f, ("Calibrate…", lambda: self.arm("calibrate")), ("Remove", self.remove_cal))
        # Only a calibration from an older version needs this button. slow_update() shows it then.
        self.adopt_row = self.row(f, ("Use with this microscope", self.adopt_cal))
        self.adopt_row.pack_forget()
        self.row(f, ("Print calibration grid…", self.print_grid))
        self.row(f, ("Correct lens from grid", self.lens_auto), ("Lens correction off", self.lens_off))
        self.cal_info = ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left")
        self.cal_info.pack(anchor="w", pady=2)
        uf = ttk.Frame(f)
        uf.pack(anchor="w", pady=4)
        ttk.Label(uf, text="Show sizes in ").pack(side="left")
        self.unit = tk.StringVar(value=self.cfg["unit"] if self.cfg["unit"] in UNITS else "mm")
        self.combo(uf, self.unit, list(UNITS), self.mark_dirty, "units", width=6).pack(side="left")
        self.head(f, "Guides")
        self.show = {k: tk.BooleanVar(value=v) for k, v in self.cfg["show"].items()}
        for k, t in (("bar", "Scale bar (needs calibration)"), ("cross", "Crosshair"), ("grid", "Grid")):
            self.check(f, t, self.show[k], self.mark_dirty)

    def tab_capture(self, f):
        """Fill the Capture tab in the frame f: camera, snapshot options, time-lapse, focus stacking and stitching."""
        self.head(f, "Camera")
        self.dev = tk.StringVar(value=self.cfg["device"])
        # dev holds the USB name of the camera. The list shows the names that the user gave.
        self.dev_shown, self.dev_list = tk.StringVar(), [AUTO]
        self.dev.trace_add("write", lambda *_: self.show_dev())
        df = ttk.Frame(f)
        df.pack(fill="x", pady=2)
        self.button(df, "Name camera…", self.name_camera).pack(side="right", padx=(4, 0))
        self.dev_box = self.combo(df, self.dev_shown, [AUTO], self.pick_dev, "device", width=12)
        self.dev_box.configure(postcommand=self.fill_dev)
        self.dev_box.pack(side="left", fill="x", expand=True)
        self.show_dev()
        self.res = tk.StringVar(value=self.cfg["res"])
        rf = ttk.Frame(f)
        rf.pack(fill="x", pady=2)
        self.button(rf, "Camera controls…", self.show_controls).pack(side="right", padx=(4, 0))
        self.res_box = self.combo(rf, self.res, RESOLUTIONS, self.reconfigure, "resolution", width=12)
        # Offer the sizes that the connected camera has, each time the user opens the list.
        self.res_box.configure(postcommand=lambda: self.res_box.configure(values=self.cam.sizes or RESOLUTIONS))
        self.res_box.pack(side="left", fill="x", expand=True)
        self.head(f, "Snapshots")
        self.fmt = tk.StringVar(value=self.cfg["fmt"])
        ff = ttk.Frame(f)
        ff.pack(anchor="w")
        for v, t in (("png", "PNG (best quality)"), ("jpg", "JPG (smaller)")):
            b = ttk.Radiobutton(ff, text=t, value=v, variable=self.fmt, takefocus=0)
            b.pack(side="left", padx=(0, 8))
            self.helper.tip(b, t)
        self.burn_var = tk.BooleanVar(value=self.cfg["burn"])
        self.clean_var = tk.BooleanVar(value=self.cfg["clean"])
        self.check(f, "Include marks and scale bar", self.burn_var)
        self.check(f, "Also save a copy without marks", self.clean_var)
        self.row(f, ("Snapshot in 3 s (no shake)", self.timer_snap))
        wf = ttk.Frame(f)
        wf.pack(fill="x", pady=2)
        ttk.Label(wf, text="When ").pack(side="left")
        self.watch_box = tk.StringVar(value=f"{self.cfg['watch_limit']:g}")
        e = ttk.Entry(wf, textvariable=self.watch_box, width=5)
        e.pack(side="left")
        self.helper.tip(e, "watch_limit")
        ttk.Label(wf, text=" % changes ").pack(side="left")
        self.watch_btn = self.button(wf, "Start watching", self.toggle_watch)
        self.watch_btn.pack(side="left", fill="x", expand=True)
        self.show_watch()                 # the watch goes on when a new theme makes the window again
        self.row(f, ("Open folder", self.open_folder), ("Change folder…", self.pick_folder))
        self.folder_lbl = ttk.Label(f, text=self.cfg["folder"], style="Dim.TLabel", wraplength=300)
        self.folder_lbl.pack(anchor="w")
        self.head(f, "Time-lapse")
        tf = ttk.Frame(f)
        tf.pack(anchor="w")
        self.lap_s, self.lap_n = tk.StringVar(value="5"), tk.StringVar(value="60")
        ttk.Label(tf, text="Every ").pack(side="left")
        e = ttk.Entry(tf, textvariable=self.lap_s, width=5)
        e.pack(side="left")
        self.helper.tip(e, "lapse_every")
        ttk.Label(tf, text=" s, pictures: ").pack(side="left")
        e = ttk.Entry(tf, textvariable=self.lap_n, width=6)
        e.pack(side="left")
        self.helper.tip(e, "lapse_count")
        self.lap_btn = self.button(f, "Start time-lapse", self.toggle_lapse)
        self.lap_btn.pack(fill="x", pady=3)
        self.head(f, "Focus stacking")
        ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left",
                  text="For tall parts: start, slowly turn the focus from bottom to top, then finish. "
                       "The sharp areas are merged into one picture.").pack(anchor="w")
        # Two buttons in one row: the tab is as high as the window, so each row counts.
        sf = ttk.Frame(f)
        sf.pack(fill="x", pady=3)
        self.stack_btn = self.button(sf, "Start focus stack", self.toggle_stack)
        self.stack_btn.pack(side="left", fill="x", expand=True, padx=1)
        self.button(sf, "Show height map", self.show_height).pack(side="left", fill="x", expand=True, padx=1)
        self.head(f, "Stitching")
        ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left",
                  text="For parts larger than the view: start, slowly slide the part below the lens, "
                       "then finish. The pieces are joined into one large picture.").pack(anchor="w")
        self.stitch_btn = self.button(f, "Start stitching", self.toggle_stitch)
        self.stitch_btn.pack(fill="x", pady=3)

    def tab_inspect(self, f):
        """Fill the Inspect tab in the frame f: part name, web search, notes, result buttons and report."""
        self.head(f, "Part")
        self.part = tk.StringVar()
        e = ttk.Entry(f, textvariable=self.part)
        e.pack(fill="x")
        self.helper.tip(e, "part")
        self.row(f, ("Read code from picture", self.read_code))
        self.head(f, "Web search")
        wf = ttk.Frame(f)
        wf.pack(fill="x")
        self.engine = tk.StringVar(value=websearch.engine(self.cfg["search_engine"]))
        self.combo(wf, self.engine, list(websearch.ENGINES), lambda: self.cfg.update(search_engine=self.engine.get()),
                   "search_engine", width=9).pack(side="left", padx=(0, 4))
        self.button(wf, "Search the web", self.web_search).pack(side="left", fill="x", expand=True)
        self.head(f, "Notes")
        self.note = tk.Text(f, height=5, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", wrap="word",
                            font=("Segoe UI", 9))
        self.note.pack(fill="x")
        self.helper.tip(self.note, "notes")
        ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left",
                  text="Each result saves a snapshot and adds a line to inspection_log.csv.").pack(anchor="w", pady=6)
        rf = ttk.Frame(f)
        rf.pack(fill="x")
        for t, s in (("PASS", "Go.TButton"), ("FAIL", "Rec.TButton"), ("CHECK", "TButton")):
            self.button(rf, t, lambda t=t: self.verdict(t), s).pack(side="left", fill="x", expand=True, padx=1)
        self.row(f, ("Create and open report", self.report), ("Report as PDF", self.report_pdf))
        self.tally = ttk.Label(f, style="Dim.TLabel")
        self.tally.pack(anchor="w", pady=4)
        self.counts = {"PASS": 0, "FAIL": 0, "CHECK": 0}

    def tab_compare(self, f):
        """Fill the Compare tab in the frame f: the reference picture, the compare mode and its slider."""
        ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left",
                  text="Compare a part with a known good one. Set the reference, swap the part, "
                       "then try Highlight, Difference or Blink.").pack(anchor="w")
        self.row(f, ("Use current view", self.set_ref), ("Clear", self.clear_ref))
        self.row(f, ("Load…", self.load_ref), ("Save reference…", self.save_ref))
        self.ref_lbl = ttk.Label(f, text="No reference set", style="Dim.TLabel")
        self.ref_lbl.pack(anchor="w", pady=3)
        self.line_up = tk.BooleanVar(value=self.cfg["line_up"])
        self.eng.line_up = self.cfg["line_up"]
        self.check(f, "Line up with the reference", self.line_up, self.sync_line_up)
        self.cmp = tk.StringVar(value="Off")
        self.combo(f, self.cmp, COMPARE, self.sync_cmp, "compare_mode").pack(fill="x", pady=4)
        ttk.Label(f, text="Split position / blend / difference strength").pack(anchor="w")
        self.cmp_scale = ttk.Scale(f, from_=0, to=1, value=0.5, command=lambda v: self.sync_cmp(), takefocus=0)
        self.cmp_scale.pack(fill="x")
        self.helper.tip(self.cmp_scale, "compare_pos")
        af = ttk.Frame(f)
        af.pack(anchor="w", pady=(10, 2))
        ttk.Label(af, text="Alarm above ").pack(side="left")
        self.alarm = tk.StringVar(value=f"{self.cfg['alarm']:g}")
        e = ttk.Entry(af, textvariable=self.alarm, width=6)
        e.pack(side="left")
        self.helper.tip(e, "alarm")
        ttk.Label(af, text=" % difference").pack(side="left")
        self.diff_lbl = ttk.Label(f, text="", style="Dim.TLabel", wraplength=300, justify="left")
        self.diff_lbl.pack(anchor="w", pady=2)
        self.head(f, "Areas to check")
        self.row(f, ("Add area…", self.add_area), ("Change area…", self.change_area), ("Remove area", self.remove_area))
        self.area_tree = ttk.Treeview(f, columns=("name", "limit", "now"), show="headings", height=4,
                                      selectmode="browse")
        for c, t, w in (("name", "Area", 130), ("limit", "Limit", 70), ("now", "Now", 90)):
            self.area_tree.heading(c, text=t)
            self.area_tree.column(c, width=w, anchor="w" if c == "name" else "e")
        self.area_tree.tag_configure("alarm", foreground=DANGER)
        self.area_tree.bind("<Double-Button-1>", lambda e: self.change_area())
        self.area_tree.pack(fill="x", pady=2)
        self.helper.tip(self.area_tree, "areas")
        self.fill_areas()

    # ---- small helpers
    def say(self, text, warn=False, secs=5):
        """Show a message in the status line for secs seconds. warn shows it in red.

        During that time slow_update() leaves the status line alone. After it, the normal
        status text comes back.
        """
        self.status.config(text=text, foreground=WARN if warn else ACC)
        self.msg_until = time.time() + secs

    def mark_dirty(self):
        """Ask for a new drawing of the canvas at the next tick(). Cheap, so call it freely."""
        self.dirty = True

    def on_key(self, e, key, fn):
        """Run the shortcut fn for a key, unless the key is meant for something else.

        e    the Tk key event.
        key  the name the key was bound with, for example "s" or "<Delete>".
        fn   the function of the shortcut.

        Returns "break" when the shortcut ran, so Tk does nothing more with the key.
        The rules, in order:
        1. F1 always works.
        2. While the user types in a text field, keys are text. Only Esc acts: it leaves the field.
        3. A letter with Ctrl held down is not a one-key shortcut (Ctrl+S must not take a snapshot).
        """
        w = self.root.focus_get()
        if key == "<F1>":
            fn()
            return "break"
        if isinstance(w, (tk.Entry, ttk.Entry, tk.Text)) and not isinstance(w, ttk.Combobox):
            if key == "<Escape>":
                self.cv.focus_set()
            return None
        if key in "sv1lfrhdpgck+=-" and e.state & 0x4:      # leave Ctrl combinations alone
            return None
        fn()
        return "break"

    def background(self, work, done=None):
        """Run file work off the UI thread, then done(result) on it.

        work  a function without arguments. It runs on the file-work thread (self.io) and
              must not touch widgets.
        done  an optional function that gets the result of work. It runs on the UI thread,
              at the next tick().

        The jobs run one at a time, in the order they were given. When work raises an
        exception, it is logged, the status line shows it, and done does not run.
        """
        def job():
            """Runs on the file-work thread. It passes the result, or the error, to the UI thread via uiq."""
            try:
                res = work()
            except Exception as e:
                log.exception("background job")
                self.uiq.put(lambda e=e: self.say(f"Failed: {e}", True, 10))
            else:
                if done:
                    self.uiq.put(lambda: done(res))
        self.io.submit(job)

    # ---- updates. The work is in microview/update.py. These functions ask the user, show
    # the progress, and close and start the app. Network work runs on a thread of its own,
    # not on the file-work thread: a slow network must never hold up the saving of pictures.
    def show_update(self):
        """Set the update button: "Check version", or "New version 1.6.0" in green when GitHub has one."""
        rel = self.new_release
        self.upd_btn.config(text=f"New version {rel.version}" if rel else "Check version",
                            style="Go.TButton" if rel else "TButton")

    def update_click(self):
        """The update button: offer the newer version when one is known, or else ask GitHub."""
        if self.new_release:
            self.offer_update()
        else:
            self.check_update(manual=True)

    def check_update(self, manual=False):
        """Ask GitHub for the newest release, without holding up the window.

        manual  True when the user asked. The app then also says "no newer version" and
                shows an error. The check at the start is quiet: a computer without
                internet gets no message.
        """
        if self.update_busy:
            return
        self.update_busy = True
        if manual:
            self.say("Asking GitHub for the newest version…")

        def work():
            """Runs on its own thread. It passes the release, or the error text, to the UI thread via uiq."""
            try:
                rel, error = update_module.latest_release(), ""
            except update_module.UpdateError as e:
                rel, error = None, str(e)
            self.uiq.put(lambda: self.update_checked(rel, error, manual))
        threading.Thread(target=work, name="update-check", daemon=True).start()

    def update_checked(self, rel, error, manual):
        """The answer of GitHub is here: show it on the update button and in the status line.

        rel     the newest release, or None when the check failed.
        error   the reason of the failure, for the user.
        manual  True when the user asked for the check, see check_update().
        """
        self.update_busy = False
        if self.closing:
            return
        if rel is None:
            log.info("update check failed: %s", error)
            if manual:
                self.say(error, True, 8)
            return
        self.new_release = rel if update_module.is_newer(rel.version) else None
        self.show_update()
        if self.new_release is None:
            if manual:
                self.say(f"Micro View {__version__} is the newest version")
        elif manual:
            self.offer_update()
        else:
            self.say(f"Micro View {rel.version} is available: click 'New version {rel.version}' at the top right",
                     secs=12)

    def offer_update(self):
        """Tell the user what the update does to this copy of the app, and start it after a Yes."""
        rel = self.new_release
        if rel is None or self.update_busy:
            return
        kind, folder = update_module.install_kind(), update_module.app_dir()
        how = {
            "installer": "The app downloads the setup program and closes. The setup program then updates the "
                         f"app in this folder and starts it again:\n\n{folder}",
            "git": "This copy is a Git clone. The app runs 'git pull --ff-only' in this folder and starts "
                   f"again:\n\n{folder}",
            "source": "The app downloads the source files and replaces the files in this folder. Then it starts "
                      f"again:\n\n{folder}",
            "manual": "This copy cannot update itself. The app opens the download page in your browser.",
        }[kind]
        ask = "Open the download page now?" if kind == "manual" else "Update now?"
        if not messagebox.askyesno("Micro View update", f"Micro View {rel.version} is available. This copy is "
                                   f"version {__version__}.\n\n{how}\n\nYour settings, pictures and projects "
                                   f"are not changed.\n\n{ask}", parent=self.root):
            return
        if kind == "installer" and not (rel.setup_url and rel.setup_sha):
            why = "has no setup program yet" if not rel.setup_url else "has no checksum, so the app cannot check it"
            messagebox.showinfo("Micro View update", f"This release {why}. The app opens the "
                                "download page in your browser.", parent=self.root)
            kind = "manual"
        if kind == "manual":
            try:
                paths.open_path(rel.page)
            except OSError as e:
                messagebox.showerror("Micro View update", f"Could not open the page:\n\n{rel.page}\n\n{e}",
                                     parent=self.root)
        elif kind == "installer":
            self.update_download(rel.setup_url, rel.setup_name, rel.setup_size, rel.setup_sha,
                                 lambda setup: self.update_leave(
                                     update_module.installer_command(setup, update_module.app_dir())))
        elif kind == "git":
            self.update_git(rel)
        else:
            self.update_download(rel.source_url, f"MicroView-{rel.version}.zip", 0, "",
                                 lambda zip_path: self.update_unpack(zip_path, rel))

    def update_download(self, url, name, size, sha, done):
        """Download an update file into a new temporary folder, with a small progress window.

        url, size, sha  the address, the size and the SHA-256 sum, see update.download().
        name            the file name to save under.
        done            a function that gets the path of the complete file. It runs on the
                        UI thread. It does not run when the download fails or the user
                        clicks Cancel. The temporary folder is then removed.
        """
        try:
            target = Path(tempfile.mkdtemp(prefix="MicroView-update-")) / name
        except OSError as e:
            messagebox.showerror("Micro View update", f"Could not make a temporary folder:\n\n{e}", parent=self.root)
            return
        self.update_busy = True
        stop, state = threading.Event(), [0, size]        # state is [bytes done, bytes in total]
        win = tk.Toplevel(self.root, bg=PANEL, padx=14, pady=12)
        win.title("Micro View update")
        win.transient(self.root)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", stop.set)
        text = ttk.Label(win, text=f"Downloading {name}…", width=52)
        text.pack(anchor="w")
        bar = ttk.Progressbar(win, length=380, mode="determinate" if size else "indeterminate", maximum=max(size, 1))
        bar.pack(pady=8)
        if not size:
            bar.start(40)
        ttk.Button(win, text="Cancel", command=stop.set, takefocus=0).pack(side="right")

        def work():
            """Runs on its own thread. error is "" for success and None when the user cancelled."""
            try:
                update_module.download(url, target, size, sha, cancelled=stop.is_set,
                                       progress=lambda n, total: state.__setitem__(slice(None), [n, total]))
                error = ""
            except update_module.UpdateCancelled:
                error = None
            except update_module.UpdateError as e:
                error = str(e)
            self.uiq.put(lambda: finish(error))

        def poll():
            """Show the progress five times in a second, as long as the window is there."""
            if not win.winfo_exists():
                return
            n, total = state
            if total and str(bar.cget("mode")) != "determinate":      # the size came with the download
                bar.stop()
                bar.config(mode="determinate")
            if total:
                bar.config(maximum=total, value=n)
            text.config(text=f"Downloading {name}:  {n / 1e6:.1f} MB" + (f" of {total / 1e6:.1f} MB" if total else ""))
            win.after(200, poll)

        def finish(error):
            """Runs on the UI thread when the download has ended."""
            self.update_busy = False
            win.destroy()
            if error == "" and not self.closing:
                return done(target)
            shutil.rmtree(target.parent, ignore_errors=True)
            if error is None:
                self.say("The update was stopped")
            elif error:
                messagebox.showerror("Micro View update", error, parent=self.root)
        threading.Thread(target=work, name="update-download", daemon=True).start()
        poll()

    def update_git(self, rel):
        """Update a Git clone: run "git pull --ff-only" on a thread of its own, then offer to start again."""
        self.update_busy = True
        self.say("Git gets the new files…", secs=180)

        def work():
            """Runs on its own thread, because Git uses the network."""
            try:
                res, error = update_module.git_update(), ""
            except update_module.UpdateError as e:
                res, error = None, str(e)
            self.uiq.put(lambda: finish(res, error))

        def finish(res, error):
            """Runs on the UI thread when Git has ended."""
            self.update_busy = False
            if error:
                self.say("The update failed", True)
                messagebox.showerror("Micro View update", error, parent=self.root)
            else:
                self.msg_until = 0        # take "Git gets the new files" off the status line
                self.update_restart(rel, res["requirements"])
        threading.Thread(target=work, name="update-git", daemon=True).start()

    def update_unpack(self, zip_path, rel):
        """Replace the source files of the app with the files of the downloaded ZIP, then offer to start again."""
        try:
            res = update_module.apply_source(zip_path)
        except update_module.UpdateError as e:
            messagebox.showerror("Micro View update", str(e), parent=self.root)
            return
        finally:
            shutil.rmtree(Path(zip_path).parent, ignore_errors=True)
        self.update_restart(rel, res["requirements"])

    def update_restart(self, rel, packages):
        """The new files are in the folder of the app: offer to start the app again.

        rel       the release that was installed.
        packages  True when requirements.txt changed. The new version can then need a Python
                  package that is not installed. The app does not start again by itself:
                  it shows the command that installs the packages.
        """
        self.new_release = None
        self.show_update()
        log.info("updated the files to %s", rel.version)
        done = f"The files of Micro View {rel.version} are in place. This window still runs version {__version__}."
        if packages:
            messagebox.showinfo("Micro View update", f"{done}\n\nThe list of needed Python packages changed. Close "
                                "Micro View and run this in a terminal, in the folder of the app. Then start "
                                "Micro View again.\n\npython -m pip install -r requirements.txt", parent=self.root)
        elif messagebox.askyesno("Micro View update", f"{done}\n\nStart Micro View again now?", parent=self.root):
            self.update_leave(*update_module.restart_command())

    def update_leave(self, cmd, folder=None):
        """Close the app, then start a program: the setup program, or the app again.

        cmd     the program and its arguments, as a list.
        folder  the folder to start it in, or None for the folder of this process.

        The app closes first, so the setup program finds no file in use and a project is
        saved before the new version opens it. close() asks about unsaved changes. When
        the user cancels there, the app stays open and nothing starts.
        """
        self.close()
        if not self.closing:
            self.say("The update was stopped, because Micro View did not close", True, 8)
            return
        try:
            subprocess.Popen(cmd, cwd=folder)
        except OSError as e:
            log.exception("start after update")
            root = tk.Tk()                # the main window is gone, so the message needs a root of its own
            root.withdraw()
            messagebox.showerror("Micro View update", f"Could not start:\n\n{cmd[0]}\n\n{e}", parent=root)
            root.destroy()

    def size(self):
        """Return (width, height) of the picture in view, or (0, 0) when there is none yet."""
        return (self.eng.out.shape[1], self.eng.out.shape[0]) if self.eng.out is not None else (0, 0)

    def mmpp(self):
        """Return the scale of the picture in view in millimetres per pixel, or None when not calibrated.

        An opened picture has its own scale, read from its file. For the camera picture the
        scale comes from the chosen calibration, but only when cal_state() finds it correct
        for this camera and this resolution.
        """
        if self.review is not None:
            return self.review_mmpp
        return self.cfg["cals"][self.cal.get()]["mm_per_px"] if self.cal_state() == "ok" else None

    def cam_ident(self):
        """Return (camera_id(), name) of the camera that took the frame in use, or ("", "")."""
        return self.frozen_ident if self.eng.still is not None and self.review is None else self.cam.source

    def cal_state(self):
        """Tell if the chosen calibration is correct for the camera picture.

        Returns one of these:
            ""         no calibration is chosen
            "unknown"  it does not say which camera made it (from version 1.5.0 or older)
            "camera"   a different camera made it
            "size"     it was made at another resolution, where a pixel has another size
            "ok"       it can be used
        The app cannot see the zoom and the focus height. The user must check these.
        """
        c, now = self.cfg["cals"].get(self.cal.get()), self.cam_ident()[0]
        if not c:
            return ""
        if not c.get("camera"):
            return "unknown"
        if now and c["camera"] != now:
            return "camera"
        return "ok" if c["res"] == self.live_res() else "size"

    def cal_problem(self):
        """Return why the chosen calibration is not in use, in words for the user, or ""."""
        n, state = self.cal.get(), self.cal_state()
        c, names = self.cfg["cals"].get(n), self.cfg.get("camera_names", {})
        if state == "unknown":
            return (f"'{n}' does not say which microscope made it, so sizes show in pixels. If you made it with "
                    "this microscope, click Use with this microscope. If not, calibrate again.")
        if state == "camera":
            return (f"'{n}' was made with a different microscope ("
                    f"{camera_label(names, c['camera'], c.get('camera_name') or c['camera'])}), so sizes "
                    f"show in pixels. Calibrate this microscope ({camera_label(names, *self.cam_ident())}).")
        return f"'{n}' is for {c['res']}, so sizes show in pixels." if state == "size" else ""

    def live_res(self):
        """Return the real size of the frame in use as text, for example "1920x1080".

        The camera can give another size than the one asked for, so the frame itself is read.
        Before the first frame, the function returns the resolution chosen in the Capture tab.
        """
        f = self.eng.still if self.eng.still is not None else self.cam.frame
        return f"{f.shape[1]}x{f.shape[0]}" if f is not None else self.res.get()

    def mark_items(self, region=None):
        """Return everything to draw over the picture, as [(colour, shapes)]: the guides, then the marks.

        region  the visible part of the picture, for the place of the scale bar. Without it
                the whole picture is used, as needed for a saved file.

        The screen (render), the snapshots and the recordings all draw this same list.
        """
        m, u, size = self.mmpp(), self.unit.get(), self.size()
        on = {k: v.get() for k, v in self.show.items()}
        items = [(GUIDE_COLOUR, guides(region or (0, 0, *size), size, m, u, on))]
        def colour(a):
            """A mark with a tolerance is green or red. Any other mark has its own colour."""
            state = tolerance(a, m)
            return a["color"] if state is None else TOL_OK if state[0] else TOL_OUT
        return [i for i in items if i[1]] + self.area_items() + [(colour(a), primitives(a, m, u)) for a in self.marks]

    # ---- adjustments
    def set_adj(self, key, val):
        """Change one image adjustment and make the engine draw the picture again.

        The engine thread reads the adjustments dict while it works. So this function never
        changes the dict in place. It builds a new dict and replaces the old one in one step.
        """
        self.eng.adj = {**self.eng.adj, key: val}
        self.eng.touch()

    def reset_adj(self):
        """Set every adjustment of the Image tab, white balance included, back to its default."""
        for k, s in self.sliders.items():
            s.set(DEFAULT_ADJ[k])
        self.mode.set("Normal")
        self.peaking.set(False)
        self.eng.adj = dict(DEFAULT_ADJ)
        self.eng.touch()

    def flip_peaking(self):
        """Switch focus peaking on or off (the K key)."""
        self.peaking.set(not self.peaking.get())
        self.set_adj("peaking", self.peaking.get())

    def flip_show(self, k):
        """Switch one guide on or off. k is "grid", "cross" or "bar"."""
        self.show[k].set(not self.show[k].get())
        self.mark_dirty()

    def auto_white(self):
        """Set the white balance from the whole picture, measured before any adjustment."""
        if self.eng.oriented is not None:
            self.set_adj("wb", white_balance(self.eng.oriented))
            self.say("White balance set from the whole picture. If one colour dominates, use Pick white.")

    def sync_still(self):
        """Tell the engine if it must apply the adjustments to the still picture.

        A frozen camera frame always gets them. An opened picture gets them only when the
        user ticked "Also adjust opened pictures", because the file already includes the
        adjustments it was saved with.
        """
        self.eng.still_adjust = self.review is None or self.adj_opened.get()
        self.eng.touch()

    def sync_line_up(self):
        """Send the box "Line up with the reference" to the engine."""
        self.eng.line_up = self.line_up.get()
        self.eng.touch()

    def sync_cmp(self):
        """Send the compare mode and the slider value to the engine. Warn when comparing cannot work."""
        self.eng.cmp_mode, self.eng.cmp_pos = self.cmp.get(), float(self.cmp_scale.get())
        self.eng.touch()
        ref = self.eng.ref
        if self.cmp.get() != "Off":
            if ref is None:
                self.say("Set a reference first", True)
            elif self.eng.plain is not None and ref.shape != self.eng.plain.shape:
                self.say("The reference has a different size or rotation from this picture", True)

    # ---- modes
    # The picture in view is in one of three modes:
    #   live    the camera picture. eng.still is None and review is None.
    #   frozen  one camera frame held still. eng.still is that frame and review is None.
    #   review  an opened picture or a focus stack. eng.still is that picture and review is
    #           its name. It has its own marks and its own scale.
    def toggle_freeze(self):
        """Freeze the live picture, or go back to live from a frozen or opened picture (the Space key)."""
        if self.review is not None or self.eng.still is not None:
            return self.go_live()
        if self.cam.frame is None:
            return self.say("No picture yet", True)
        self.frozen_ident = self.cam.source
        self.eng.still = self.eng.undistort(self.cam.frame)
        self.freeze_btn.config(text="Go live", style="Go.TButton")
        self.eng.touch()
        self.record("Picture frozen")

    def go_live(self, by_user=True):
        """Show the live camera picture again (the L key).

        by_user  False when the app itself does this, for example before a project closes. The
                 project log then gets no entry.

        After a review this puts back the marks and the orientation the camera picture had.
        The marks of the opened picture are dropped.
        """
        self.cancel()
        if by_user and self.eng.still is not None:
            self.record("Back to the live picture")
        if self.review is not None:
            self.review, self.marks, self.eng.orient = None, self.live_marks, self.live_orient
            self.fit = True
        self.eng.still = None
        self.sync_still()
        self.freeze_btn.config(text="Freeze", style="TButton")

    def open_dialog(self):
        """Ask the user for a picture file and open it for review (Ctrl+O)."""
        p = filedialog.askopenfilename(initialdir=self.cfg["folder"],
                                       filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp")])
        if p:
            self.open_image(p)

    def open_image(self, path):
        """Open a picture file for review. Its scale is taken from the file, when it has one."""
        try:
            img, meta = load_image(path)
        except Exception as e:
            return self.say(f"Can't open that picture: {e}", True)
        self.show_still(img, meta.get("mm_per_px"), Path(path).name)
        self.record("Picture opened", Path(path).name)

    def show_still(self, img, mmpp, name):
        """Put a picture in view for review, in place of the camera picture.

        img   the picture (BGR).
        mmpp  its scale in millimetres per pixel, or None.
        name  the text for the status line.

        The marks and the orientation of the camera picture are set aside first, but only
        when the app is not in review already. So opening a second picture does not lose them.
        The picture is shown without rotation and starts with no marks.
        """
        self.cancel()
        if self.review is None:
            self.live_marks, self.live_orient = self.marks, self.eng.orient
        self.review, self.review_mmpp, self.marks = name, mmpp, []
        self.eng.orient, self.eng.still = (0, False), img
        self.fit = True
        self.sync_still()
        self.freeze_btn.config(text="Go live", style="Go.TButton")

    def turn(self, op):
        """Rotate / mirror after the current orientation, taking the marks along.

        op  "R" a quarter turn clockwise, "H" mirror left to right, "V" turn upside down as a
            mirror image (flip top to bottom).

        Two things change together:
        - The orientation (k quarter turns, then a mirror fl), which the engine applies to
          every frame. The mirror comes after the turn. So when the picture is mirrored, one
          more turn clockwise on screen is one turn less before the mirror. A flip top to
          bottom is the same as a half turn plus a mirror.
        - The marks. They are stored in pixels of the picture as shown, so each point moves
          to the place the same spot of the part has after the operation. fn does that, with
          w and h the size before the operation.
        Not allowed during a recording, because a turn changes the size of the video frames.
        """
        if self.eng.out is None:
            return
        if self.eng.writer is not None:
            return self.say("Stop recording before rotating", True)
        w, h = self.size()
        k, fl = self.eng.orient
        if op == "R":
            k, fn = k + (-1 if fl else 1), lambda x, y: (h - 1 - y, x)
        elif op == "H":
            fl, fn = not fl, lambda x, y: (w - 1 - x, y)
        else:
            k, fl, fn = k + 2, not fl, lambda x, y: (x, h - 1 - y)
        self.cancel()
        self.marks = [{**a, "pts": [fn(*p) for p in a["pts"]]} for a in self.marks]
        self.eng.orient, self.fit = (k % 4, fl), True
        self.eng.touch()
        if self.review is not None:       # the rotation of the live picture is a setting, see log_settings()
            self.record("Opened picture turned", actionlog.turned(self.eng.orient))

    def reconfigure(self):
        """Use the camera and the resolution chosen in the Capture tab. The camera thread connects again."""
        self.cfg["device"], self.cfg["res"] = self.dev.get(), self.res.get()
        self.chosen = self.dev.get()
        self.cam.configure(self.dev.get(), self.res.get())
        self.fit = True

    def camera_text(self, usb):
        """Return the name to show for the camera with this USB name. AUTO stays as it is.

        The camera can be disconnected now. Its camera_id() then comes from the saved names.
        """
        names, ident = self.cfg["camera_names"], self.cam.idents.get(usb)
        if ident is None:
            ident = next((i for i, e in names.items() if isinstance(e, dict) and e.get("usb") == usb), "")
        return camera_label(names, ident, usb)

    def show_dev(self):
        """Show the chosen camera in the camera list, with the name that the user gave it."""
        self.dev_shown.set(self.camera_text(self.dev.get()))

    def fill_dev(self):
        """Fill the camera list, each time the user opens it, from what the camera thread found last."""
        self.dev_list = [AUTO, *dict.fromkeys(self.cam.names)]      # no double names, in the same order
        self.dev_box.configure(values=[self.camera_text(n) for n in self.dev_list])

    def pick_dev(self):
        """Use the camera that the user picked in the camera list."""
        i = self.dev_box.current()
        if 0 <= i < len(self.dev_list):
            self.dev.set(self.dev_list[i])
            self.reconfigure()

    def name_camera(self):
        """Ask for a name for the connected camera, and use it wherever the app shows the camera.

        The name belongs to the camera model (its USB id), so it is the same at another USB port.
        An empty name brings back the USB name.
        """
        ident, usb = self.cam.source
        if not self.cam.connected or not ident:
            return self.say("Connect the camera first. Then you can give it a name.", True)
        names, now = self.cfg["camera_names"], camera_label(self.cfg["camera_names"], ident, usb)
        while True:
            text = simpledialog.askstring("Name camera", f"Name for the camera '{usb.strip()}', "
                                                         "which gives the picture now.\n"
                                                         "Leave it empty to use the USB name again:",
                                          initialvalue=now.strip(), parent=self.root)
            if text is None:
                return
            now = " ".join(text.split())
            problem = camera_name_problem(now, ident, usb, names, self.cam.idents)
            if not problem:
                break
            messagebox.showerror("Name camera", problem, parent=self.root)
        names.pop(ident, None)
        if now and now != usb.strip():
            names[ident] = {"name": now, "usb": usb}
        self.save_settings()
        self.show_dev()
        self.say(f"This camera is now called '{now or usb.strip()}'")

    def remember_camera(self):
        """Note the camera in use as the microscope for "Auto". slow_update() calls this.

        Only a camera that the user selected by name and that gives a picture counts. A camera
        that came with the settings of a project does not count: the project can come from a
        different computer.
        """
        ident, name = self.cam.source
        if self.cam.connected and ident and name == self.dev.get() == self.chosen and ident != self.cfg["microscope"]:
            self.cfg["microscope"] = self.cam.microscope = ident
            self.save_settings()

    def show_controls(self):
        """Open the window with the controls of the camera, or bring it to the front."""
        if self.controls_win:
            return self.controls_win.win.lift()
        self.controls_win = CameraControls(self)

    def ask_camera(self):
        """Show or hide the question "Which camera is your microscope?" over the picture. slow_update() calls this.

        The question is not a dialog, so the user can still open a picture or a project. It goes
        away by itself when the microscope is connected.
        """
        names = self.cam.choices[:6] if self.review is None and self.dev.get() == AUTO else []
        if names == self.asked:
            return
        self.asked = names
        for w in self.ask_box.winfo_children():
            w.destroy()
        if not names:
            return self.ask_box.place_forget()

        def pick(name):
            """Use the camera that the user clicked."""
            self.dev.set(name)
            self.reconfigure()

        for text, font in (("Which camera is your microscope?", ("Segoe UI", 12, "bold")),
                           ("If it is not in this list, plug it in and choose PC Camera on its screen.\n"
                            "Micro View remembers your choice.", ("Segoe UI", 9))):
            tk.Label(self.ask_box, text=text, font=font, bg=PANEL, fg=FG, justify="left").pack(anchor="w", pady=(0, 6))
        for n in names:
            # after(): the click removes this button, and that must not happen in its own command
            b = ttk.Button(self.ask_box, text=self.camera_text(n), takefocus=0,
                           command=lambda n=n: self.root.after(1, pick, n))
            self.helper.tip(b, "device", register=False)
            b.pack(fill="x", pady=2)
        self.ask_box.place(in_=self.cv, relx=0.5, rely=0.5, anchor="center")
        self.ask_box.lift()

    # ---- view
    # Two coordinate systems are in use:
    #   image pixels   a position in the picture. The marks are stored in these.
    #   canvas pixels  a position on the screen canvas. The mouse events come in these.
    # The view is three numbers: scale (canvas pixels per image pixel) and ox, oy (the canvas
    # position of the top left corner of the picture). So:  canvas = image * scale + (ox, oy).
    def to_img(self, x, y):
        """Return the image position of the canvas position (x, y). The result can be outside the picture."""
        return ((x - self.ox) / self.scale, (y - self.oy) / self.scale)

    def to_cv(self, p):
        """Return the canvas position of the image position p."""
        return (p[0] * self.scale + self.ox, p[1] * self.scale + self.oy)

    def set_fit(self):
        """Show the whole picture, as large as the window allows (the F key). render() does the math."""
        self.fit = True
        self.mark_dirty()

    def zoom_to(self, s, at=None):
        """Set the zoom to s canvas pixels per image pixel, limited to 0.05..20.

        at  a canvas position that must stay where it is, normally the mouse position.
            Without it the centre of the canvas stays in place.

        The function first notes which image point is under "at". After the change of scale
        it sets ox and oy so that the same image point is under "at" again.
        """
        x, y = at or (self.cv.winfo_width() / 2, self.cv.winfo_height() / 2)
        ix, iy = self.to_img(x, y)
        self.scale, self.fit = min(20.0, max(0.05, s)), False
        self.ox, self.oy = x - ix * self.scale, y - iy * self.scale
        self.mark_dirty()

    def zoom_by(self, f, at=None):
        """Multiply the zoom by f. See zoom_to() for "at"."""
        self.zoom_to(self.scale * f, at)

    def on_wheel(self, e, turn=None):
        """Mouse wheel: zoom in or out by one step, around the mouse position.

        turn is +1 or -1 on Linux, where the wheel arrives as a button. On Windows and macOS
        it is None, and the direction is the sign of e.delta.
        """
        self.zoom_by(1.2 if (turn or e.delta) > 0 else 1 / 1.2, (e.x, e.y))

    def pan_start(self, e):
        """Start moving the picture: remember where the mouse holds it."""
        self.pan_from = (e.x - self.ox, e.y - self.oy)

    def pan_move(self, e):
        """Move the picture with the mouse. This ends the fitted view."""
        if self.pan_from:
            self.ox, self.oy, self.fit = e.x - self.pan_from[0], e.y - self.pan_from[1], False
            self.mark_dirty()

    def render(self):
        """Draw the canvas: the visible part of the picture, then the guides and marks over it.

        Called from tick() when the engine has a new picture or something else changed (dirty).

        Only the part of the picture that is in view is scaled and sent to Tk. At a high zoom
        that part is small, so drawing stays fast. The marks are not part of the picture: they
        are canvas items with the tag "ov". They are deleted and made again each time, so they
        stay thin and sharp at every zoom.
        """
        img = self.eng.out
        if img is None:
            return
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        h, w = img.shape[:2]
        if cw < 10 or ch < 10:
            return
        # Fitted view: the largest scale at which the whole picture fits, with the picture in
        # the centre of the canvas.
        if self.fit:
            self.scale = min(cw / w, ch / h)
            self.ox, self.oy = (cw - w * self.scale) / 2, (ch - h * self.scale) / 2
        s = self.scale
        # (x0, y0)-(x1, y1) is the part of the picture inside the canvas, in whole image pixels:
        # the canvas corners converted to image positions and limited to the picture.
        # It is empty when the user moved the picture fully out of view.
        x0, y0 = max(0, int(-self.ox / s)), max(0, int(-self.oy / s))
        x1, y1 = min(w, math.ceil((cw - self.ox) / s)), min(h, math.ceil((ch - self.oy) / s))
        self.cv.delete("ov")
        if x1 <= x0 or y1 <= y0:
            self.cv.itemconfig(self.img_item, state="hidden")
            return
        # Scale that part to its size on screen. The method depends on the zoom: averaging when
        # the picture gets smaller (no flicker), hard pixel edges at 4x and above (so single
        # camera pixels can be judged), and smooth in between.
        size = (max(1, round((x1 - x0) * s)), max(1, round((y1 - y0) * s)))
        interp = cv2.INTER_AREA if s < 1 else cv2.INTER_NEAREST if s >= 4 else cv2.INTER_LINEAR
        crop = cv2.cvtColor(cv2.resize(img[y0:y1, x0:x1], size, interpolation=interp), cv2.COLOR_BGR2RGB)
        # Keep the PhotoImage in an attribute. Tk shows nothing when Python frees the object.
        # A new PhotoImage for each frame is slow, so the pixels go into the one that is there.
        im = Image.fromarray(crop)
        if self.photo is not None and (self.photo.width(), self.photo.height()) == im.size:
            self.photo.paste(im)
        else:
            self.photo = ImageTk.PhotoImage(im)
        self.cv.itemconfig(self.img_item, image=self.photo, state="normal")
        self.cv.coords(self.img_item, self.ox + x0 * s, self.oy + y0 * s)
        items = self.mark_items((x0, y0, x1, y1))
        if self.draft and len(self.draft["pts"]) > 1:
            items.append((self.draft["color"], primitives(self.draft, self.mmpp(), self.unit.get())))
        for col, prims in items:
            for pr in prims:
                if pr[0] != "text":
                    self.draw(col, pr)
        self.draw_labels([(col, pr) for col, prims in items for pr in prims if pr[0] == "text" and pr[2]])
        self.draw_stitch_map()

    def draw_labels(self, texts):
        """Draw the labels on the canvas, over all lines. texts is a list of (colour, "text" shape).

        A label that covers another one moves a little, see place_labels(). A thin line then
        shows the place that it belongs to.
        """
        cv, kw = self.cv, dict(tags="ov")
        found = []
        for col, pr in texts:
            t = cv.create_text(*self.to_cv(pr[1]), text=pr[2], fill=col, justify="center",
                               font=("Segoe UI Semibold", 10), **kw)
            found.append((t, cv.bbox(t)))
        shifts = place_labels([((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[2] - b[0] + 8, b[3] - b[1] + 4)
                               for _, b in found], [len(pr) > 3 for _, pr in texts])
        for (col, pr), (dx, dy) in zip(texts, shifts):
            if dx or dy:
                x, y = self.to_cv(pr[1])
                cv.create_line(x, y, x + dx, y + dy, fill=col, width=1, **kw)
        for (t, b), (dx, dy) in zip(found, shifts):
            cv.create_rectangle(b[0] + dx - 4, b[1] + dy - 2, b[2] + dx + 4, b[3] + dy + 2, fill=LABEL_BACK,
                                outline="", **kw)
            if dx or dy:
                cv.move(t, dx, dy)
            cv.tag_raise(t)

    def draw(self, col, pr):
        """Draw one shape from primitives() or guides() on the canvas, in the colour col. Labels: draw_labels().

        The shape is in image pixels, and to_cv() converts each point. Line widths and text
        size are in screen pixels, so they do not change with the zoom. This is the screen
        twin of render_overlay(), which draws the same shapes into saved files.
        """
        k, cv, kw = pr[0], self.cv, dict(tags="ov")
        if k == "circle":
            (x, y), r = self.to_cv(pr[1]), pr[2] * self.scale
            cv.create_oval(x - r, y - r, x + r, y + r, outline=col, width=2, **kw)
        elif k == "cap":
            a, b = self.to_cv(pr[1]), self.to_cv(pr[2])
            cv.create_line(*cap_ends(a, b, 7), fill=col, width=2, **kw)
        elif k == "arrow":
            cv.create_line(self.to_cv(pr[1]), self.to_cv(pr[2]), fill=col, width=2, arrow="last",
                           arrowshape=(14, 16, 6), **kw)
        else:
            cv.create_line(*[self.to_cv(p) for p in pr[1]], fill=GRID_COLOUR if k == "grid" else col,
                           width={"grid": 1, "bar": 5}.get(k, 2), **kw)

    # ---- drawing with the mouse
    # A mark that is being drawn is in self.draft. Its last point follows the mouse. There are
    # two ways to draw:
    #   drag    Distance, Rectangle, Circle, Arrow (and Calibrate): press, drag, let go.
    #   clicks  Angle and Area: one click for each point. An Angle ends by itself at the third
    #           point. An Area ends with a double-click or the Enter key.
    def arm(self, what):
        """Start a one-time mouse job: "calibrate" (drag a known length) or "white" (click a white spot).

        The job goes before the chosen tool for the next click or drag, and then ends.
        """
        self.cancel()
        self.special = what
        self.say("Drag along something of known length, such as a ruler" if what == "calibrate"
                 else "Click something that should be white or grey", secs=30)

    def cancel(self):
        """Drop the mark that is being drawn and end a one-time mouse job. Finished marks stay."""
        self.draft = self.special = None
        if self.eng.show_ref:             # the user was marking an area
            self.eng.show_ref = False
            self.eng.touch()
        self.mark_dirty()

    def escape(self):
        """The Esc key: leave the innermost thing only.

        In order: end the tour, or cancel the drawing or one-time job, or leave full screen,
        or go back to the Pan tool.
        """
        if self.helper.touring:
            self.helper.end()
        elif self.draft or self.special:
            self.cancel()
            self.msg_until = 0
        elif self.is_full:
            self.fullscreen()
        else:
            self.tool.set("Pan")

    def on_down(self, e):
        """Left button pressed on the canvas: start a mark, add a point to it, or do a one-time job.

        The cases, in order:
        1. Pick white: set the white balance from the clicked spot. A click outside the
           picture is ignored and the job stays active.
        2. Calibrate: works like the Distance tool. on_up() finishes it.
        3. Pan: start moving the picture.
        4. Note: ask for the text and add the mark at once.
        5. Angle or Area with a drawing in progress: the click fixes the point that followed
           the mouse and adds a new one to follow it.
        6. Anything else: start a new mark with two points at the mouse. The second follows it.
        """
        self.cv.focus_set()
        if self.eng.out is None:
            return
        p, tool = self.to_img(e.x, e.y), self.tool.get()
        w, h = self.size()
        if self.special == "white":
            if 0 <= p[0] < w and 0 <= p[1] < h:
                self.set_adj("wb", white_balance(self.eng.oriented, p))
                self.say("White balance set")
                self.special = None
            return
        if self.special == "calibrate":
            tool = "Distance"
        if self.special == "area":
            tool = "Rectangle"
        if tool == "Pan":
            return self.pan_start(e)
        if tool == "Note":
            text = simpledialog.askstring("Note", "Text:", parent=self.root)
            if text:
                self.add_mark({"type": "Note", "pts": [p], "color": self.color.get(), "text": text})
            return
        if tool in ("Angle", "Area") and self.draft:
            if tool == "Area" and math.dist(self.to_cv(self.draft["pts"][-2]), (e.x, e.y)) < 4:
                return                    # second click of a double-click
            self.draft["pts"].append(p)
            # An angle has three points. The fourth is only the new point for the mouse, so
            # take it off again and finish the mark.
            if tool == "Angle" and len(self.draft["pts"]) == 4:
                self.draft["pts"].pop()
                self.add_mark(self.draft)
                self.draft = None
            return
        self.draft = {"type": tool, "pts": [p, p], "color": self.color.get()}

    def snap_point(self, e):
        """Return the image position of the mouse event e, with the Shift rule applied.

        With Shift held down (bit 1 of e.state) while a Distance, Arrow or Angle is drawn, the
        line from the last fixed point is turned to the nearest step of 45 degrees. The
        length of the line stays the distance to the mouse.
        """
        p = self.to_img(e.x, e.y)
        if self.draft and e.state & 1 and self.draft["type"] in ("Distance", "Arrow", "Angle"):
            a = self.draft["pts"][-2]
            d, ang = math.dist(a, p), round(math.atan2(p[1] - a[1], p[0] - a[0]) / (math.pi / 4)) * math.pi / 4
            p = (a[0] + d * math.cos(ang), a[1] + d * math.sin(ang))
        return p

    def on_move(self, e):
        """Mouse moved: remember its image position for the status line, and move the last point of a draft."""
        self.cursor = self.to_img(e.x, e.y)
        if self.draft:
            self.draft["pts"][-1] = self.snap_point(e)
            self.mark_dirty()

    def on_drag(self, e):
        """Mouse moved with the left button down: stretch the mark being drawn, or else move the picture."""
        if self.draft:
            self.on_move(e)
        else:
            self.pan_move(e)

    def on_up(self, e):
        """Left button released: finish a mark that is drawn by dragging.

        Angle and Area are drawn with clicks, so a release does nothing for them. A drag
        shorter than 4 screen pixels is taken as a click by mistake and makes no mark. A
        calibration drag makes no mark either: its length in pixels goes to finish_cal().
        """
        self.pan_from = None
        d = self.draft
        if not d or d["type"] in ("Angle", "Area"):
            return
        d["pts"][-1] = self.snap_point(e)
        self.draft = None
        self.mark_dirty()
        if math.dist(*d["pts"]) * self.scale < 4:
            return
        if d["type"] == "Distance":
            # Edge snap: each end moves along the line to the nearest sharp edge. The reach is
            # 14 screen pixels, so it is the same for the hand at each zoom.
            if self.snap_var.get() and self.eng.oriented is not None:
                reach = max(3, round(14 / self.scale))
                d["pts"] = list(analysis.snap_distance(self.eng.oriented, *d["pts"], reach=reach))
            if self.special != "calibrate":
                tol = self.tolerance_input()
                if tol:
                    d["tol"] = tol
        if self.special == "calibrate":
            self.special = None
            return self.finish_cal(math.dist(*d["pts"]))
        if self.special == "area":
            return self.finish_new_area(*d["pts"])
        if d["type"] == "Arrow":
            d["text"] = simpledialog.askstring("Arrow", "Label (optional):", parent=self.root) or ""
        self.add_mark(d)

    def on_double(self, e):
        """Tk sends quick second clicks here instead of to on_down.

        A double-click near the last fixed point of an Area finishes the area. Any other
        quick second click must work like a normal click, so it goes on to on_down().
        """
        if self.draft and self.draft["type"] == "Area" and \
                math.dist(self.to_cv(self.draft["pts"][-2]), (e.x, e.y)) < 6:
            self.finish_area()
        else:
            self.on_down(e)

    def finish_area(self):
        """Finish the Area being drawn (double-click or the Enter key). It needs at least three fixed points."""
        d = self.draft
        if d and d["type"] == "Area" and len(d["pts"]) >= 4:
            d["pts"].pop()                # last point only follows the mouse
            self.add_mark(d)
            self.draft = None

    def add_mark(self, a):
        """Add a finished mark to the picture in view."""
        self.marks.append(a)
        self.mark_dirty()
        self.record("Mark added", self.mark_text(a))

    def mark_text(self, a):
        """Return a mark as text for the project log: its type and its label, for example "Distance: 2.51 mm"."""
        label = " ".join(p[2] for p in primitives(a, self.mmpp(), self.unit.get()) if p[0] == "text" and p[2])
        return f"{a['type']}: {label}" if label else a["type"]

    def undo(self):
        """Drop the mark being drawn, or else remove the last finished mark (Ctrl+Z)."""
        if self.draft:
            self.draft = None
        elif self.marks:
            self.record("Mark removed", self.mark_text(self.marks.pop()))
        self.mark_dirty()

    def clear_marks(self):
        """Remove all marks from the picture in view (the Delete key)."""
        if self.marks:
            self.record("All marks removed", f"{len(self.marks)} mark(s)")
        self.marks.clear()
        self.cancel()

    def tolerance_input(self):
        """Return the tolerance from the Measure tab as (nominal, allowed difference) in mm, or None.

        Both boxes are in the unit that is chosen for sizes. An empty Nominal box means no
        tolerance. Text that is not a length, or a picture that is not calibrated, gives a
        message and no tolerance.
        """
        if not self.nominal.get().strip():
            return None
        if not self.mmpp():
            self.say("Calibrate first to use a tolerance", True)
            return None
        try:
            f = UNITS[self.unit.get()]
            return parse_length(self.nominal.get()) * f, parse_length(self.tol.get() or "0.0001") * f
        except ValueError:
            self.say("Nominal and tolerance must be numbers, such as 2.5 and 0.05", True)
            return None

    def count_objects(self):
        """Find the separate objects in the picture and mark each one with its outline.

        The live picture is frozen first, so the outlines stay on the objects. Each object
        becomes an Area mark. So the area and the outline length show on the picture, and
        Copy values gives the list for a spreadsheet.
        """
        if self.eng.plain is None:
            return self.say("No picture yet", True)
        if self.eng.still is None:
            self.toggle_freeze()

        def run():
            """Find the objects in the frozen picture and mark them."""
            img = self.eng.plain
            outlines, bright = analysis.find_objects(img)
            if not outlines:
                return self.say("No objects found. The objects must be clearly darker or brighter "
                                "than the background.", True, 8)
            col = self.color.get()
            # Not with add_mark(): one entry in the project log is enough for all outlines.
            self.marks += [{"type": "Area", "pts": pts, "color": col} for pts in outlines]
            self.mark_dirty()
            self.record("Objects counted", f"{len(outlines)} {'bright' if bright else 'dark'} objects")
            areas = [abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 2 for p in outlines]
            self.say(f"{len(outlines)} {'bright' if bright else 'dark'} objects. Mean area "
                     f"{fmt_area(sum(areas) / len(areas), self.mmpp(), self.unit.get())}. "
                     "Copy values gives the list.", secs=12)
        self.root.after(250, run)         # wait for the engine to show the frozen frame

    def save_template(self):
        """Save the marks of the picture in a file, to use them again on the next part."""
        if not self.marks:
            return self.say("No marks to save", True)
        p = filedialog.asksaveasfilename(parent=self.root, initialdir=self.cfg["folder"], defaultextension=".mvmarks",
                                         filetypes=[("Micro View marks", "*.mvmarks")], title="Save marks")
        if not p:
            return
        try:
            Path(p).write_text(json.dumps({"version": 1, "size": list(self.size()), "marks": self.marks}, indent=1),
                               "utf-8")
        except OSError as e:
            return self.say(f"Could not save the marks: {e}", True, 10)
        self.say(f"{len(self.marks)} mark(s) saved in {Path(p).name}")
        self.record("Marks saved", f"{len(self.marks)} mark(s) in {p}")

    def load_template(self, path=None):
        """Put the marks of a saved file on the picture in view, in place of its marks.

        The marks are scaled when the picture has another size than the one they were made
        on. The sizes are measured again on this picture, so each mark shows its new value
        and a tolerance is checked again.
        """
        p = path or filedialog.askopenfilename(parent=self.root, initialdir=self.cfg["folder"], title="Load marks",
                                               filetypes=[("Micro View marks", "*.mvmarks")])
        if not p:
            return
        try:
            data = json.loads(Path(p).read_text("utf-8"))
            w, h = self.size()
            fx, fy = w / data["size"][0], h / data["size"][1]
            marks = []
            for a in data["marks"]:
                if a["type"] not in TOOLS:
                    raise ValueError(a["type"])
                marks.append({**a, "pts": [(float(x) * fx, float(y) * fy) for x, y in a["pts"]]})
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as e:
            return self.say(f"Could not load the marks: {e}", True, 10)
        self.cancel()
        self.marks[:] = marks
        self.mark_dirty()
        self.say(f"{len(marks)} mark(s) loaded. Move the part until they fit.")
        self.record("Marks loaded", f"{len(marks)} mark(s) from {p}")

    def lens_auto(self):
        """Find the lens correction from the live picture of a printed grid, and switch it on.

        The search runs on the file-work thread, on the camera frame without correction.
        """
        frame = self.cam.frame
        if self.eng.still is not None or frame is None:
            return self.say("The lens correction needs the live picture", True)
        self.say("Looking at the lines…", secs=30)

        def done(found):
            """UI thread: use the lens correction that estimate_lens() found, or say why there is none."""
            if found is None:
                return self.say("Not enough straight lines. Show the printed calibration grid, in focus.", True, 10)
            k, lines, before, after = found
            if abs(k) < 0.003 or before < 0.25:
                self.set_lens(0.0)
                return self.say(f"The lens needs no correction: {lines} lines are straight already.", secs=10)
            self.set_lens(k)
            self.say(f"Lens corrected. The lines were {before:.1f} px from straight, now {after:.1f} px. "
                     "Calibrate again.", secs=15)
        self.background(lambda: analysis.estimate_lens(frame), done)

    def set_lens(self, k):
        """Set the lens number in the engine and the settings. 0 switches the correction off."""
        self.eng.lens = self.cfg["lens"] = float(k)
        self.eng.touch()

    def lens_off(self):
        """Switch the lens correction off."""
        self.set_lens(0.0)
        self.say("Lens correction is off")

    def show_height(self):
        """Show the height map of the last focus stack as a still picture."""
        if self.height is None:
            return self.say("Make a focus stack first", True)
        depth, count = self.height
        self.show_still(analysis.height_picture(depth, count), self.mmpp(), "Height map (not saved yet)")
        self.say("Height map: blue is low, red is high. Press S to save it.", secs=10)
        self.record("Height map shown")

    def read_code(self):
        """Read a QR code or a barcode in the picture and put its text in the Part box."""
        if self.eng.plain is None:
            return self.say("No picture yet", True)
        text = analysis.read_code(self.eng.plain)
        if not text:
            return self.say("No code found. Fill the view with the code, in focus.", True, 8)
        self.part.set(text.strip()[:80])
        self.say(f"Code read: {text.strip()[:60]}")
        self.record("Code read", text.strip()[:80])

    def alarm_limit(self):
        """Return the alarm limit of the Compare tab in percent, or None when the box holds no number."""
        try:
            v = float(self.alarm.get().replace(",", "."))
            return v if v >= 0 else None
        except ValueError:
            return None

    def auto_notes(self):
        """Return the facts that the app adds to the notes of an inspection result, as text.

        These are the tolerance checks of the marks and the difference to the reference part.
        """
        out, m = [], self.mmpp()
        states = [s for s in (tolerance(a, m) for a in self.marks) if s]
        if states:
            inside = sum(s[0] for s in states)
            out.append(f"Tolerance: {inside} of {len(states)} measurements inside")
        d, limit = self.eng.diff, self.alarm_limit()
        if d is not None:
            out.append(f"Difference to reference: {d:.1f} %" + (" (ALARM)" if limit is not None and d > limit else ""))
        elif self.eng.match is False:
            out.append("The picture does not fit the reference, so it was not compared")
        for a, r in self.eng.found if self.eng.match is not False else ():
            out.append(f"Area {a['name']}: {area_text(r, ' (ALARM)')}")
        return ". ".join(out)

    def report_pdf(self):
        """Make the inspection report as a PDF file from the log, and open it."""
        folder = Path(self.cfg["folder"])
        try:
            with open(folder / "inspection_log.csv", newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
        except FileNotFoundError:
            return self.say("No inspections logged yet", True)
        except OSError as e:
            return self.say(f"Could not read the log: {e}", True, 10)
        out = folder / "inspection_report.pdf"
        self.say("Writing the PDF report…", secs=60)

        def done(pages):
            """UI thread, after the report is written: tell the user and open it."""
            self.say(f"PDF report saved: {pages} page(s)")
            self.record("PDF report made", f"{pages} page(s)")
            self.refresh_gallery()
            try:
                paths.open_path(out)
            except OSError as e:
                self.say(f"The report is saved, but it did not open: {e}", True, 10)
        self.background(lambda: analysis.pdf_report(rows, folder, out), done)

    def copy_values(self):
        """Copy the measured values of all marks to the clipboard, one line per mark.

        Each line is the type of the mark, a tab, and the label text of the mark. A
        spreadsheet puts the two in separate columns on paste.
        """
        rows = [f"{a['type']}\t" + " ".join(p[2].replace("\n", ", ") for p in
                                            primitives(a, self.mmpp(), self.unit.get()) if p[0] == "text")
                for a in self.marks]
        if not rows:
            return self.say("Nothing measured yet", True)
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(rows))
        self.say(f"Copied {len(rows)} value(s)")
        self.record("Values copied", f"{len(rows)} value(s)")

    def web_search(self):
        """Copy the picture to the clipboard and open the page of the chosen search engine.

        The picture is the one in view, with the image adjustments and without marks: a mark
        would change what the search finds. The app sends nothing. The user pastes the picture
        on the page, and the status line tells how. When the copy fails, background() shows
        why, and the page does not open.
        """
        img = self.eng.out
        if img is None or (self.eng.still is None and not self.cam.connected):
            return self.say("No picture to search for", True)
        name = websearch.engine(self.engine.get())
        page, hint = websearch.ENGINES[name]
        window = self.root.winfo_id()     # asked here: only the UI thread can use widgets

        def copied(_):
            """UI thread, after the copy: open the page and tell the user what to do there."""
            try:
                paths.open_path(page)
            except OSError as e:
                return self.say(f"The picture is copied, but {name} did not open: {e}", True, 10)
            self.say(f"Picture copied. On the {name} page: {hint}", secs=30)
            self.record("Picture copied for a web search", name)
        self.background(lambda: websearch.copy(websearch.small(img), window), copied)

    def finish_cal(self, px):
        """Finish a calibration: ask for the real length of the line the user dragged.

        px  the length of the line in image pixels.

        The scale is the real length in millimetres divided by px. For an opened picture
        the scale belongs to that picture only and is not saved. For the camera picture
        the function asks for a name and a note, and saves the scale as a calibration with
        set_cal(). It asks before it replaces the calibration of a different microscope.
        """
        t = simpledialog.askstring("Calibrate", f"How long is that line, in {self.unit.get()}?\n"
                                                "(for example 5, 0.5 or 1/8)", parent=self.root)
        if not t:
            return
        try:
            mmpp = parse_length(t) * UNITS[self.unit.get()] / px
        except ValueError:
            return messagebox.showerror("Calibrate", "Please enter a length above zero, such as 5 or 1/8.")
        if self.review is not None:
            self.review_mmpp = mmpp
            self.mark_dirty()
            self.record("Opened picture calibrated", f"{self.review}: {mmpp:.4g} mm per pixel")
            return self.say("Calibrated this picture")
        cals, (cam, cam_name), names = self.cfg["cals"], self.cam_ident(), self.cfg.get("camera_names", {})
        cam_name = camera_label(names, cam, cam_name)
        # Offer the name in use only when that calibration belongs to this microscope.
        name = "Default" if "Default" not in cals else cam_name
        if self.cal_state() in ("ok", "size"):
            name = self.cal.get()
        name = simpledialog.askstring("Calibrate", "Name for this setup:", initialvalue=name, parent=self.root)
        name = (name or "").strip()
        if not name:
            return
        old = cals.get(name, {})
        owner = camera_label(names, old.get("camera"), old.get("camera_name") or "an unknown microscope")
        if old and old.get("camera") != cam and not messagebox.askyesno(
                "Calibrate", f"'{name}' belongs to {owner}.\n\n"
                             f"Replace it with the calibration of {cam_name}?"):
            return self.say("Calibration not saved", True)
        note = simpledialog.askstring("Calibrate", "Zoom position and focus height of this setup\n"
                                                   "(a note for you, it can stay empty):",
                                      initialvalue=old.get("note", ""), parent=self.root)
        self.set_cal(name, mmpp, (note or "").strip())

    def set_cal(self, name, mmpp, note=""):
        """Save a calibration under a name, choose it and write the settings.

        The camera and the resolution in use are saved with it. The scale is only right for
        these, and cal_state() checks them. note is the text of the user about the zoom.
        """
        cam, cam_name = self.cam_ident()
        self.cfg["cals"][name] = {"mm_per_px": mmpp, "res": self.live_res(), "camera": cam,
                                  "camera_name": cam_name, "note": note}
        self.cal.set(name)
        self.cal_box.config(values=["", *self.cfg["cals"]])
        self.sync_cfg()
        self.save_settings()
        self.mark_dirty()
        self.say(f"Calibration '{name}' saved")

    def adopt_cal(self):
        """Connect an old calibration to the microscope in use, after the user confirms.

        Only for a calibration that does not say which camera made it. The calibration of a
        different microscope is never correct here, so the function refuses that one.
        """
        n, state, (cam, cam_name) = self.cal.get(), self.cal_state(), self.cam_ident()
        if not state:
            return self.say("Choose a calibration first", True)
        if state in ("camera", "size"):
            return self.say(self.cal_problem(), True, secs=10)
        if state == "ok":
            return self.say(f"'{n}' already belongs to a microscope")
        if self.review is not None or not cam:
            return self.say("This needs the live picture of the microscope", True)
        shown = camera_label(self.cfg.get("camera_names", {}), cam, cam_name)
        if messagebox.askyesno("Use with this microscope", f"Did you make '{n}' with this microscope ({shown})?\n\n"
                                                           "If you are not sure, click No and calibrate again."):
            old = self.cfg["cals"][n]
            self.cfg["cals"] = {**self.cfg["cals"], n: {**old, "camera": cam, "camera_name": cam_name}}
            self.sync_cfg()
            self.save_settings()
            self.mark_dirty()
            self.say(self.cal_problem() or f"'{n}' now belongs to {shown}")

    def remove_cal(self):
        """Remove the chosen calibration, after the user confirms."""
        n = self.cal.get()
        if n and messagebox.askyesno("Remove calibration", f"Remove the calibration '{n}'?"):
            self.cfg["cals"].pop(n, None)
            self.cal.set("")
            self.cal_box.config(values=["", *self.cfg["cals"]])
            self.mark_dirty()

    def print_grid(self):
        """Let the user pick a calibration grid, then print or open it.

        Opens a small window over the main window. The grid that fits the unit in use is
        chosen at the start: Imperial for inches and mils, Metric for the rest. The buttons
        call send_grid(). The window takes all input (grab_set) until it closes.
        """
        win = tk.Toplevel(self.root, bg=PANEL, padx=14, pady=12)
        win.title("Print calibration grid")
        win.transient(self.root)
        win.resizable(False, False)
        kind = tk.StringVar(value="Imperial" if self.unit.get() in ("in", "mil") else "Metric")
        ttk.Label(win, text="Choose a grid", style="Head.TLabel").pack(anchor="w", pady=(0, 4))
        for name, g in calibration.GRIDS.items():
            ttk.Radiobutton(win, text=g["label"], value=name, variable=kind, takefocus=0).pack(anchor="w", pady=1)
        ttk.Label(win, style="Dim.TLabel", wraplength=330, justify="left",
                  text="Print at 100% (Actual size), not Fit to page. Then check the print with a ruler. "
                       "Print sends the page to your default printer. Open shows it first, so you can "
                       "choose a printer.").pack(anchor="w", pady=(8, 10))
        bf = ttk.Frame(win)
        bf.pack(fill="x")
        for t, cmd, s in (("Print", lambda: self.send_grid(kind.get(), "print", win), "Go.TButton"),
                          ("Open", lambda: self.send_grid(kind.get(), "open", win), "TButton"),
                          ("Cancel", win.destroy, "TButton")):
            ttk.Button(bf, text=t, command=cmd, style=s, takefocus=0).pack(side="left", fill="x", expand=True, padx=1)
        win.bind("<Escape>", lambda e: win.destroy())
        win.update_idletasks()
        win.geometry(f"+{self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2}"
                     f"+{self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_height()) // 3}")
        win.grab_set()

    def send_grid(self, kind, verb, win=None):
        """Print or open the PDF of a calibration grid.

        kind  a key of calibration.GRIDS.
        verb  "print" sends the file to the default printer, "open" shows it in the PDF program.
        win   the window to close first (the one from print_grid).

        The operating system does the work (see paths.open_path). On Windows the program
        that is registered for PDF files prints. When no program on the computer can print a
        PDF by itself, the print request fails. The file is then opened, so the user can
        print it from there.
        """
        try:
            path = calibration.grid_file(kind)
        except OSError as e:
            log.exception("could not write the calibration grid")
            return self.say(f"Could not write the calibration grid: {e}", True)
        if win is not None:
            win.destroy()
        try:
            paths.open_path(path, verb)
        except OSError:
            if verb != "print":
                log.exception("could not open the calibration grid")
                return self.say(f"Could not open {path}", True)
            try:                          # no program on this PC prints PDFs by itself: show it instead
                paths.open_path(path)
            except OSError:
                log.exception("could not open the calibration grid")
                return self.say(f"Could not print or open {path}", True)
            self.record("Calibration grid opened", kind)
            return self.say("The grid is open. Print it from there at 100% (Actual size)", secs=10)
        self.record("Calibration grid printed" if verb == "print" else "Calibration grid opened", kind)
        self.say("Grid sent to your default printer. Check it with a ruler before you calibrate" if verb == "print"
                 else "The grid is open. Print it at 100% (Actual size)", secs=10)

    # ---- saving
    def folder(self):
        """Return the capture folder as a Path, and make it when it is missing. Can raise OSError.

        While a project is open, this is the work folder of the project.
        """
        p = Path(self.cfg["folder"])
        p.mkdir(parents=True, exist_ok=True)
        return p

    def snap(self, folder=None, stem=None, quiet=False, done=None, why=""):
        """Save the current picture; returns its path, or None when there is nothing to save.

        folder  where to save. Without it: the capture folder.
        stem    the file name without extension. Without it: the date and time to the
                millisecond, plus the part name from the Inspect tab when there is one.
        quiet   True for the pictures of a time-lapse: no message, no flash, no gallery
                update and no clean copy.
        done    a function without arguments to run on the UI thread after the file is written.
        why     the reason, for the project log, when the user did not take the snapshot by hand.

        The function returns at once. Everything the file needs is collected here on the UI
        thread: the picture, the scale and the marks as they are now. The slow part (drawing
        the marks into the picture and writing the file) runs on the file-work thread.
        So the returned path is the file that is going to exist, not one that exists already.
        """
        img = self.eng.out
        if img is None or (self.eng.still is None and not self.cam.connected):
            self.say("No live picture to save", True)
            return None
        try:
            folder = folder or self.folder()
        except OSError as e:
            self.say(f"Can't use the capture folder: {e}", True, 10)
            return None
        part = safe_name(self.part.get())
        stem = stem or datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")[:-3] + (f"_{part}" if part else "")
        path = folder / f"{stem}.{self.fmt.get()}"
        meta = {"mm_per_px": self.mmpp()}
        items = self.mark_items() if self.burn_var.get() else []
        clean = self.clean_var.get() and bool(items) and not quiet
        proj = None if quiet else self.project       # a time-lapse has one entry in the log, not one for each picture

        def work():
            """File-work thread: draw the marks in and write the picture, and the clean copy when asked."""
            size = (img.shape[1], img.shape[0])
            save_image(path, burn(img, render_overlay(size, items)), meta)
            if clean:
                save_image(path.with_stem(path.stem + "_clean"), img, meta)
            self.write_log(proj, "Snapshot saved", f"{path.name}{', ' if why else ''}{why}")

        def after(_):
            """UI thread, after the file is written: tell the user, flash the canvas white, run done."""
            if not quiet:
                self.say(f"Saved {path.name}")
                self.refresh_gallery()
                self.cv.config(bg=FLASH)
                self.root.after(60, lambda: self.cv.config(bg=STAGE))
            if done:
                done()
        self.background(work, after)
        return path

    def timer_snap(self, left=3):
        """Count down three seconds, then take a snapshot. The user can let go of the stand in that time.

        left  the seconds that remain. The function calls itself once a second with one less.
              A new click while a countdown runs is ignored.
        """
        if left == 3 and self.timer_left:
            return
        self.timer_left = left
        if left:
            self.say(f"Snapshot in {left}…")
            self.root.after(1000, lambda: self.timer_snap(left - 1))
        else:
            self.snap()

    def toggle_watch(self):
        """Start to watch the picture for a change, or stop. Each change gives a snapshot, see microview/watch.py.

        The snapshots are normal ones: they go into the capture folder, or into the open project.
        """
        if self.watch:
            n, self.watch = self.watch.saved, None
            self.show_watch()
            self.record("Watching stopped", f"{n} {'picture' if n == 1 else 'pictures'} saved")
            return self.say(f"Stopped watching. {n} {'picture' if n == 1 else 'pictures'} saved")
        limit = watch.read_limit(self.watch_box.get())
        if limit is None:
            return self.say(f"Type a change from {watch.LIMITS[0]:g} to {watch.LIMITS[1]:g} %", True)
        self.watch, self.watch_key, self.watch_next = watch.Watch(limit), None, 0.0
        self.show_watch()
        self.record("Watching started", f"Snapshot at a change of {limit:g} %")
        self.say(f"Watching. A snapshot follows when more than {limit:g} % of the picture changes "
                 "and it is still again", secs=8)

    def show_watch(self, paused=False):
        """Set the text of the watch button: what a click does, the change now and the number of snapshots."""
        w = self.watch
        text = ("Start watching" if w is None else f"Stop  (paused, {w.saved} saved)" if paused else
                f"Stop  {w.now:.1f} %, {w.saved} saved")
        if text != self.watch_btn.cget("text"):
            self.watch_btn.config(text=text, style="TButton" if w is None else "Rec.TButton")

    def step_watch(self):
        """Give the live picture to the watch, and take a snapshot when it says so. tick() calls this while it runs.

        The frame is the engine picture after the rotation and before the adjustments, so a slider or
        a compare mode is not a change. The watch pauses while the picture is frozen, the camera is
        away, or a focus stack or stitching runs: there the user moves the focus or the part. Another
        camera, picture size or rotation gives a new start, because the old view does not fit it.
        """
        now, w = time.time(), self.watch
        if now < self.watch_next:
            return
        self.watch_next = now + watch.EVERY
        f = self.eng.oriented
        if (f is None or self.eng.still is not None or not self.cam.connected
                or self.stack is not None or self.stitch is not None or self.joining is not None):
            w.pause()
            return self.show_watch(paused=True)
        key = self.cam.source, f.shape, tuple(self.eng.orient)
        if key != self.watch_key:
            self.watch_key = key
            w.restart()
        w.limit = watch.read_limit(self.watch_box.get()) or w.limit      # the user can change it at any time
        if w.look(f, time.monotonic()):
            change = w.now
            path = self.snap(done=lambda: self.say(f"{change:.0f} % changed. Saved {path.name}", secs=8),
                             why=f"{change:.0f} % of the picture changed")
            if path is None:              # the folder is away. snap() told the user, so stop and leave its message
                self.watch = None
            else:
                w.saved += 1
        self.show_watch()

    def toggle_rec(self):
        """Start a video recording in the capture folder, or stop the one that runs (the V key).

        The engine thread writes the frames. This function only opens and closes the file.
        """
        if self.eng.writer is not None:
            self.eng.stop_rec()
            self.rec_btn.config(text="Record", style="TButton")
            self.record("Video saved", self.rec_path.name)
            return self.say(f"Saved {self.rec_path.name}")
        try:
            self.rec_path = self.folder() / datetime.now().strftime("%Y-%m-%d_%H-%M-%S_video.mp4")
            self.update_rec_overlay()
            self.eng.start_rec(self.rec_path)
        except (OSError, RuntimeError) as e:
            return self.say(str(e), True)
        self.rec_btn.config(text="Stop", style="Rec.TButton")
        self.record("Video started", self.rec_path.name)

    def update_rec_overlay(self):
        """Give the engine the marks to draw into the video, when they changed.

        tick() calls this all the time during a recording. Drawing the overlay is slow, so
        the function first compares a key (the picture size and the text form of all shapes)
        with the key of the last overlay. It draws a new overlay only when the key differs.
        """
        items = self.mark_items() if self.burn_var.get() else []
        key = (self.size(), repr(items))
        if key != getattr(self, "ov_key", None):
            self.ov_key, self.eng.overlay = key, render_overlay(self.size(), items)

    def toggle_lapse(self):
        """Start a time-lapse with the numbers from the Capture tab, or stop the one that runs.

        Each time-lapse gets its own new folder inside the capture folder. self.lapse holds
        its state: dir, every (seconds), left (pictures to go), n (pictures taken), next
        (the time of the next picture) and files (the paths saved so far).
        """
        if self.lapse:
            return self.end_lapse()
        try:
            every, count = float(self.lap_s.get()), int(self.lap_n.get())
            if not (0.5 <= every <= 86400 and 1 <= count <= 100000):
                raise ValueError
        except ValueError:
            return self.say("Time-lapse needs 0.5 s or more, and at least 1 picture", True)
        try:
            d = self.folder() / datetime.now().strftime("timelapse_%Y-%m-%d_%H-%M-%S")
            d.mkdir()
        except OSError as e:
            return self.say(f"Can't create the time-lapse folder: {e}", True, 10)
        self.lapse = dict(dir=d, every=every, left=count, n=0, next=time.time(), files=[])
        self.lap_btn.config(text="Stop time-lapse", style="Rec.TButton")
        self.record("Time-lapse started", f"{d.name}: {count} picture(s), one each {every:g} s")

    def step_lapse(self):
        """Take the next time-lapse picture when it is due. tick() calls this while a time-lapse runs.

        A picture is taken only from the live camera. While the picture is frozen or the
        camera is away, the time-lapse waits and takes no picture for that turn.
        """
        L = self.lapse
        if time.time() < L["next"]:
            return
        # Plan the next picture from the planned time, not from now, so the rhythm does not
        # drift. After a long stop, start again from now, so missed turns are not caught up.
        L["next"] = max(L["next"] + L["every"], time.time())
        if self.eng.still is not None or not self.cam.connected:
            return self.say("Time-lapse is waiting for the live picture", True)
        p = self.snap(L["dir"], f"{L['n']:05d}", quiet=True)
        if p:
            L["files"].append(p)
            L["n"] += 1
            L["left"] -= 1
            self.say(f"Time-lapse: {L['n']} saved, {L['left']} to go", secs=L["every"] + 1)
        if L["left"] <= 0:
            self.end_lapse()

    def end_lapse(self):
        """End the time-lapse and join its pictures into the video timelapse.mp4 in its folder.

        The video plays 15 pictures per second. With fewer than two pictures there is no video.
        """
        L, self.lapse = self.lapse, None
        self.lap_btn.config(text="Start time-lapse", style="TButton")
        files = L["files"]
        self.record("Time-lapse ended", f"{L['dir'].name}: {len(files)} picture(s)")
        if len(files) < 2:
            return

        def work():
            """File-work thread: read the pictures back and write them as video frames.

            This job waits in the same queue as the picture saves, so all pictures are on disk
            when it starts. The first picture sets the size of the video. A picture of another
            size is scaled to it.
            """
            first = load_image(files[0])[0]
            h, w = first.shape[:2]
            wr = cv2.VideoWriter(str(L["dir"] / "timelapse.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 15, (w, h))
            if not wr.isOpened():
                raise RuntimeError("could not create the time-lapse video")
            try:
                for p in files:
                    f = load_image(p)[0]
                    wr.write(f if f.shape == first.shape else cv2.resize(f, (w, h)))
            finally:
                wr.release()
        self.say("Building the time-lapse video…", secs=60)
        self.background(work, lambda _: self.say(f"Time-lapse saved in {L['dir'].name}", secs=8))

    def toggle_stack(self):
        """Start collecting frames for a focus stack, or finish and merge the frames.

        Start: self.stack holds the frames, the time of the next frame and the orientation
        at the start. step_stack() then adds a frame every 0.4 s while the user turns the focus.
        Finish: focus_stack() merges the raw frames on the file-work thread. After that the
        result gets the orientation and the adjustments, like a live frame, but without focus
        peaking. The result is shown as a still picture and is not saved yet.
        """
        if self.stack is None:
            if self.eng.still is not None or not self.cam.connected:
                return self.say("Focus stacking needs the live picture", True)
            self.stack = dict(frames=[], next=0, orient=self.eng.orient)
            self.stack_btn.config(text="Finish focus stack", style="Rec.TButton")
            return self.record("Focus stack started")
        st, self.stack = self.stack, None
        self.stack_btn.config(text="Start focus stack", style="TButton")
        frames = st["frames"]
        if len(frames) < 2:
            return self.say("Not enough pictures for a stack", True)
        adj, mmpp = {**self.eng.adj, "peaking": False}, self.mmpp()
        self.say(f"Merging {len(frames)} pictures…", secs=120)

        def merge():
            """File-work thread: merge, then give the picture and the depth the lens correction and the orientation."""
            img, depth = focus_stack(frames, with_depth=True)
            img, depth = (orient(self.eng.undistort(p), *st["orient"]) for p in (img, depth))
            return adjust(img, adj), depth

        def done(result):
            """UI thread: show the merged picture, with the scale that was in use at the finish."""
            img, depth = result
            self.height = (depth, len(frames))
            self.show_still(img, mmpp, "Focus stack (not saved yet)")
            self.record("Focus stack finished", f"{len(frames)} pictures")
            self.say("Focus stack ready. Press S to save it. Show height map shows the heights.", secs=10)
        self.background(merge, done)

    def step_stack(self):
        """Add one camera frame to the focus stack when it is due. tick() calls this while a stack runs.

        The stack is cancelled when the frame size changes, because all frames must have
        one size. At 40 frames the stack finishes by itself, to limit memory and merge time.
        """
        st = self.stack
        if time.time() < st["next"] or not self.cam.connected:
            return
        frames, f = st["frames"], self.cam.frame
        if frames and f.shape != frames[0].shape:
            self.stack = None
            self.stack_btn.config(text="Start focus stack", style="TButton")
            return self.say("Focus stack cancelled: the resolution changed", True)
        st["next"] = time.time() + 0.4
        frames.append(f)
        self.say(f"Focus stack: {len(frames)} of max 40. Turn the focus slowly.")
        if len(frames) >= 40:
            self.toggle_stack()

    def toggle_stitch(self, full=False):
        """Start live stitching, or finish it and show the large picture.

        full  True when stitching finishes by itself because the picture has its largest
              size. The message then says so, or the user thinks that stitching failed.

        Start: self.stitch holds the Stitcher, the last frame it got and the small map for
        the corner of the canvas. step_stitch() then gives it each new camera frame while
        the user slides the part.
        Finish: the file-work thread lines up all pieces (see Stitcher.finish) and gives the
        picture the adjustments, like a live frame but without focus peaking. That takes some
        seconds. Until it ends, self.joining has the text for the user, which shows above the
        picture and on the button, and the button is locked: a second click would start a new
        run, and the finished picture would then cancel it. The result is shown as a still
        picture and is not saved yet. Its scale is the scale of the live picture, so measurements on it are valid.
        """
        if self.joining is not None:
            return self.say("The app still joins the pieces. Wait until the large picture shows", True)
        if self.stitch is None:
            if self.eng.still is not None or not self.cam.connected:
                return self.say("Stitching needs the live picture", True)
            self.stitch = dict(st=Stitcher(), frame=None, map=None, view=None, small=None, empty=None)
            self.stitch_btn.config(text="Finish stitching", style="Rec.TButton")
            return self.record("Stitching started")
        s, self.stitch = self.stitch, None
        self.stitch_btn.config(text="Start stitching", style="TButton")
        self.mark_dirty()                 # remove the map from the canvas
        st = s["st"]
        if st.pieces < 2:
            return self.say("Nothing to stitch: the part did not move", True)
        adj, mmpp = {**self.eng.adj, "peaking": False}, self.mmpp()
        self.show_joining(0)
        shown = [0]

        def progress(part):
            """File-work thread: show how much of the work is done, in steps of 5 %."""
            step = int(part * 20) * 5
            if step > shown[0]:
                shown[0] = step
                self.uiq.put(lambda: self.show_joining(step))

        def work():
            """File-work thread: join the pieces. The button is free again at the end, also after an error."""
            try:
                return adjust(st.finish(progress), adj)
            finally:
                self.uiq.put(lambda: self.show_joining(None))

        def done(img):
            """UI thread: show the large picture, with the scale that was in use at the finish."""
            self.show_still(img, mmpp, "Stitched picture (not saved yet)")
            self.record("Stitching finished", f"{img.shape[1]} x {img.shape[0]} pixels")
            why = "The picture reached its largest size, so stitching finished. " if full else ""
            self.say(f"{why}Stitched picture ready: {img.shape[1]} x {img.shape[0]} pixels. Press S to save it.",
                     full, secs=30 if full else 10)
        self.background(work, done)

    def show_joining(self, percent):
        """Show how far the joining of the pieces is, and lock the stitch button. None: it is done."""
        self.joining = None if percent is None else f"Joining the pieces… {percent} %"
        self.stitch_btn.config(text=self.joining or "Start stitching")
        self.stitch_btn.state(["!disabled" if self.joining is None else "disabled"])
        if self.joining:
            self.say(f"{self.joining} Wait until the large picture shows.", secs=120)
        self.mark_dirty()

    def step_stitch(self):
        """Give the newest camera frame to the running stitching. tick() calls this while it runs.

        The frame is the engine picture after orientation and before adjustments, so the
        pieces do not change when the user moves a slider. Stitching is cancelled when the
        frame size changes (another resolution or a rotation), because the pieces would
        no longer fit together. When the mosaic is full, it finishes by itself.
        """
        s = self.stitch
        f = self.eng.oriented
        if f is None or f is s["frame"] or not self.cam.connected:
            return
        s["frame"], st = f, s["st"]
        try:
            state = st.add(f)
        except ValueError:
            self.stitch = None
            self.stitch_btn.config(text="Start stitching", style="TButton")
            self.mark_dirty()
            return self.say("Stitching cancelled: the picture size changed", True)
        if state == stitch_module.FULL:
            return self.toggle_stitch(full=True)
        if state == stitch_module.ADDED or s["map"] is None:
            s["small"], view = st.preview(STITCH_MAP)
            s["empty"] = st.empty(STITCH_MAP)
        else:
            view = st.preview_view(STITCH_MAP)
        # The map is made again for each frame, because the dashed line around the empty
        # areas moves. The picture is small, so this takes about one millisecond.
        marked = stitch_module.show_empty(s["small"], s["empty"], time.time() * STITCH_ANT_SPEED,
                                          themes.bgr(STAGE), themes.bgr(EDGE), themes.bgr(FG), themes.bgr(STAGE))
        s["map"] = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(marked, cv2.COLOR_BGR2RGB)))
        s["view"] = view
        # The hint. A state can last for one frame only, and a hint that changes each frame
        # cannot be read. So a hint stays for STITCH_HINT_SECS, except when a piece goes in:
        # the user must see that at once.
        now = time.time()
        if state == stitch_module.ADDED or state != s.get("state") and now - s.get("since", 0) >= STITCH_HINT_SECS:
            s["state"], s["since"] = state, now
        level, short, text = STITCH_HINTS.get(s["state"], STITCH_HINTS[stitch_module.OK])
        if level == "go" and st.nearly_full():
            level, short, text = STITCH_ALMOST_FULL
        s["hint"] = level, short
        w, h = st.extent()
        self.say(f"Stitching: {st.pieces} pieces, {w} x {h} pixels. {text}", level != "go", secs=2)
        self.dirty = True

    def draw_stitch_map(self):
        """Draw the small map of the mosaic in the top right corner of the canvas. render() calls this.

        The map shows what is stitched so far. Its empty areas have stripes and a moving
        dashed line at their edge, see stitch.show_empty(). The frame on it is the current view. Above the
        picture is the hint: what the user must do now. The hint and the frame have one
        colour: the colour of the main action when all is good, the warning colour when the
        user must wait or slow down, and the danger colour when the position is lost.
        The items have the tag "ov", so render() removes them with the marks.
        """
        s = self.stitch
        if self.joining is None and (not s or s["map"] is None):
            return
        level, short = ("wait", self.joining) if self.joining else s.get("hint", ("go", ""))
        colour, ink = {"go": (GO, GO_TEXT), "wait": (WARN, STAGE), "stop": (DANGER, DANGER_TEXT)}[level]
        if short:
            mid = self.cv.winfo_width() // 2
            label = self.cv.create_text(mid, 30, text=short, fill=ink, font=("Segoe UI Semibold", 16), tags="ov")
            x0, y0, x1, y1 = self.cv.bbox(label)
            self.cv.tag_lower(self.cv.create_rectangle(x0 - 16, y0 - 7, x1 + 16, y1 + 7, fill=colour, outline=EDGE,
                                                       tags="ov"), label)
        if self.joining:
            return                            # stitching is over: there is no map
        mw, mh = s["map"].width(), s["map"].height()
        x, y = self.cv.winfo_width() - mw - 12, 12
        self.cv.create_rectangle(x - 3, y - 3, x + mw + 3, y + mh + 3, fill=STAGE, outline=EDGE, tags="ov")
        self.cv.create_image(x, y, image=s["map"], anchor="nw", tags="ov")
        x0, y0, x1, y1 = (max(0, min(lim, v)) for v, lim in zip(s["view"], (mw, mh, mw, mh)))
        self.cv.create_rectangle(x + x0, y + y0, x + x1, y + y1, width=2, tags="ov", outline=colour)

    # ---- folder, gallery, inspections
    def pick_folder(self):
        """Let the user choose another capture folder. Not possible while a project is open."""
        if self.project:
            return self.say("Captures go into the open project. Close the project to use a folder", True, 8)
        d = filedialog.askdirectory(initialdir=self.cfg["folder"])
        if d:
            self.cfg["folder"] = d
            self.folder_lbl.config(text=d)
            self.refresh_gallery()

    def open_folder(self):
        """Show the capture folder in the file manager."""
        try:
            paths.open_path(self.folder())
        except OSError as e:
            self.say(str(e), True)

    def set_theme(self, name):
        """Switch to another colour theme now, and keep the choice for this computer.

        Tk widgets keep the colours they were made with. So this function makes the main
        window again: it reads the controls into the settings, removes all widgets, sets the
        new colours and calls build(). The camera, the picture, the marks and the open
        project are not in the widgets, so they stay as they are.
        Not possible during a recording, time-lapse or focus stack, because their buttons
        hold the state of that work.

        Never call this from the command of a menu or of another widget that it removes:
        Tk crashes when a widget is removed while its own command runs. Use root.after().
        """
        if name == self.cfg["theme"]:
            return
        if self.capturing():
            return self.say("Stop the recording, time-lapse, focus stack or stitching first", True)
        self.sync_cfg()
        tab = self.side.index("current")
        if self.helper.touring:
            self.helper.end()
        self.helper.hide_tip()
        self.cfg["theme"] = name
        if self.base_cfg is not None:
            self.base_cfg["theme"] = name
        use_theme(name)
        for w in self.root.winfo_children():          # also closes the Project files window and dialogs
            w.destroy()
        self.files_win = self.controls_win = self.log_win = None
        self.thumbs, self.photo, self.shown_seq = [], None, -1
        self.helper = Help(self, types.SimpleNamespace(**globals()))
        self.build()
        self.side.select(tab)
        self.show_project()
        self.unsaved_t = 0.0
        self.refresh_gallery()
        self.mark_dirty()
        self.save_settings()
        self.say(f"Theme: {name}")

    def reveal(self, path):
        """Show a file in the file manager."""
        try:
            paths.reveal(path)
        except OSError as e:
            self.say(str(e), True)

    def locations(self):
        """Show where the app keeps its files, and let the user open or change each place.

        Three places are shown:
        - the capture folder, for snapshots and videos that are not in a project
        - the project folder, where the dialogs for project files start
        - the data folder, with the settings file and the log file

        The first two are settings of this computer. The data folder is changed with
        paths.move_data_dir(), which copies the settings and leaves a pointer to the new
        folder. The capture folder cannot change while a project is open, because the
        captures then go into the project.
        """
        global SETTINGS_FILE, LOG_FILE
        win = tk.Toplevel(self.root, bg=PANEL, padx=14, pady=12)
        win.title("File locations")
        win.transient(self.root)
        win.resizable(False, False)
        home = self.base_cfg if self.project else self.cfg     # the settings of this computer
        labels = {}

        def show():
            """Show the three folders that are in use now."""
            labels["folder"].config(text=home["folder"])
            labels["projects"].config(text=home["projects"])
            labels["data"].config(text=str(SETTINGS_FILE.parent))

        def choose(key, title):
            """Ask for a new folder. key is its setting: "folder" (captures) or "projects"."""
            d = filedialog.askdirectory(parent=win, title=title, initialdir=home[key], mustexist=False)
            if not d:
                return
            home[key] = self.cfg[key] = str(Path(d))
            if key == "folder":
                self.folder_lbl.config(text=home[key])
                self.refresh_gallery()
            self.save_settings()
            show()

        def choose_data():
            """Ask for a new folder for the settings and the log, and move the settings there."""
            global SETTINGS_FILE, LOG_FILE
            d = filedialog.askdirectory(parent=win, title="Folder for the settings and the log",
                                        initialdir=str(SETTINGS_FILE.parent), mustexist=False)
            if not d:
                return
            # The new folder must belong to this window too, or a second start would not find it.
            new = self.only if Path(d).resolve() == self.only.folder.resolve() else single.OneWindow(d)
            if not new.claim():
                return messagebox.showerror("File locations", "A different Micro View window uses this folder. "
                                            "Close that window, or select a different folder.", parent=win)
            self.sync_cfg()
            self.save_settings()          # the copy must hold the settings as they are now
            try:
                paths.move_data_dir(d)
            except OSError as e:
                if new is not self.only:
                    new.release()
                return messagebox.showerror("File locations", f"Micro View cannot use this folder:\n\n{e}", parent=win)
            SETTINGS_FILE, LOG_FILE = paths.settings_file(), paths.log_file()
            if new is not self.only:
                self.only.release()
                self.only = new
            self.save_settings()
            show()
            self.say("Settings folder changed. The log file moves there at the next start", secs=8)

        def reset():
            """Use the standard folders for captures and projects again."""
            if not self.project:
                home["folder"] = self.cfg["folder"] = str(paths.default_captures())
                self.folder_lbl.config(text=home["folder"])
                self.refresh_gallery()
            home["projects"] = self.cfg["projects"] = str(paths.default_projects())
            self.save_settings()
            show()

        def open_dir(path):
            """Show a folder in the file manager. A missing folder is made first."""
            try:
                Path(path).mkdir(parents=True, exist_ok=True)
                paths.open_path(path)
            except OSError as e:
                messagebox.showerror("File locations", str(e), parent=win)

        rows = (("folder", "Captures", "Snapshots and videos that are not in a project.",
                 lambda: choose("folder", "Folder for captures"), "disabled" if self.project else "normal"),
                ("projects", "Projects", "Where the windows for project files start.",
                 lambda: choose("projects", "Folder for projects"), "normal"),
                ("data", "Settings and log", f"The files {paths.SETTINGS_NAME} and {paths.LOG_NAME}.",
                 choose_data, "disabled" if paths.data_dir_fixed() else "normal"))
        for key, head, text, change, state in rows:
            ttk.Label(win, text=head, style="Head.TLabel").pack(anchor="w", pady=(6, 0))
            ttk.Label(win, text=text, style="Dim.TLabel").pack(anchor="w")
            line = ttk.Frame(win)
            line.pack(fill="x", pady=2)
            labels[key] = ttk.Label(line, width=62, anchor="w", wraplength=430, justify="left")
            labels[key].pack(side="left", padx=(0, 8))
            ttk.Button(line, text="Change…", command=change, state=state, takefocus=0).pack(side="left", padx=1)
            ttk.Button(line, text="Open", takefocus=0,
                       command=lambda k=key: open_dir(labels[k].cget("text"))).pack(side="left", padx=1)
        note = "These places belong to your user account on this computer."
        if self.project:
            note += " A project is open, so captures go into the project."
        if paths.data_dir_fixed():
            note += f" The settings folder is set by {paths.ENV_HOME}."
        ttk.Label(win, text=note, style="Dim.TLabel", wraplength=560, justify="left").pack(anchor="w", pady=(10, 8))
        bf = ttk.Frame(win)
        bf.pack(fill="x")
        ttk.Button(bf, text="Use the standard folders", command=reset, takefocus=0).pack(side="left")
        ttk.Button(bf, text="Close", command=win.destroy, style="Go.TButton", takefocus=0).pack(side="right")
        show()
        win.bind("<Escape>", lambda e: win.destroy())
        win.update_idletasks()
        win.geometry(f"+{self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2}"
                     f"+{self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_height()) // 3}")
        win.grab_set()

    def refresh_gallery(self):
        """Fill the strip at the bottom with the 16 newest snapshots of the capture folder.

        Only PNG and JPG files directly in the folder are shown, not those in sub-folders
        (so not the pictures of a time-lapse). Reading and shrinking the files runs on the
        file-work thread. That also means the list is read after any save that is waiting.
        """
        folder = Path(self.cfg["folder"])

        def work():
            """File-work thread: return [(path, small picture)], newest first. Skip files that cannot be read."""
            files = [p for p in folder.glob("*") if p.suffix.lower() in (".png", ".jpg")] if folder.is_dir() else []
            out, kept = [], {}
            for p in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:16]:
                try:
                    st = p.stat()
                    key = (p, st.st_mtime_ns, st.st_size)     # a changed file has a different key
                    small = self.small.get(key)
                    if small is None:
                        with open_picture(p) as im:
                            im.thumbnail((124, 74))
                            small = im.convert("RGB")
                    kept[key] = small
                    out.append((p, small))
                except OSError:
                    log.warning("no thumbnail for %s", p.name)
            self.small = kept             # only the pictures of the strip stay in memory
            return out

        def show(items):
            """UI thread: replace the labels of the gallery.

            self.thumbs keeps the PhotoImage objects alive, or Tk shows empty labels.
            A click opens the picture. A right-click opens the menu of gallery_menu().
            """
            if folder != Path(self.cfg["folder"]):
                return                    # a project opened or closed meanwhile: these pictures are from the old place
            for w in self.gal.winfo_children():
                w.destroy()
            self.thumbs = [ImageTk.PhotoImage(im) for _, im in items]
            if not items:
                tk.Label(self.gal, text="Pictures of this project appear here. Click one to open and measure it; "
                                        "right-click for more." if self.project else
                                        "Snapshots appear here. Click one to open and measure it; "
                                        "right-click to find the file.", bg=BG, fg=DIM).pack(side="left", padx=10)
            for (p, _), ph in zip(items, self.thumbs):
                b = tk.Label(self.gal, image=ph, bg=BG, cursor="hand2")
                b.pack(side="left", padx=3, pady=4)
                self.helper.tip(b, "gallery", register=False)
                b.bind("<Button-1>", lambda e, p=p: self.open_image(p))
                for click in RIGHT_CLICK:
                    b.bind(click, lambda e, p=p: self.gallery_menu(e, p))
        self.background(work, show)

    def verdict(self, result):
        """Log an inspection result for the part: save a snapshot and add a line to inspection_log.csv.

        result  "PASS", "FAIL" or "CHECK".

        The line is written only after the snapshot is on disk (the "done" of snap), so the
        log never names a picture that does not exist.
        """
        part, note = self.part.get().strip(), self.note.get("1.0", "end").strip()
        if not part:
            return self.say("Type a part name first", True)
        when, auto = datetime.now().strftime("%Y-%m-%d %H:%M:%S"), self.auto_notes()

        def logged():
            """UI thread, after the snapshot is saved: add the line to the log and update the tally.

            A new log file starts with a byte order mark (utf-8-sig) and a header line. With
            the mark, Excel reads the file as UTF-8. Excel locks the file while it is open,
            which is the usual reason for the error message below.
            """
            path = Path(self.cfg["folder"]) / "inspection_log.csv"
            try:
                new = not path.exists()
                with open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as fh:
                    w = csv.writer(fh)
                    if new:
                        w.writerow(["time", "part", "result", "notes", "picture"])
                    w.writerow([when, part, result, ". ".join(t for t in (note, auto) if t), img.name])
            except OSError as e:
                return messagebox.showerror("Inspection log", "The result was not logged. Close inspection_log.csv "
                                                              f"if it is open, then try again.\n\n{e}")
            self.counts[result] += 1
            self.tally.config(text="This session:  " + "   ".join(f"{k} {v}" for k, v in self.counts.items()))
            self.note.delete("1.0", "end")
            self.say(f"{part}: {result} logged")
            self.record("Inspection result", f"{part}: {result}" + (f". {note}" if note else ""))
        img = self.snap(done=logged)

    def report(self):
        """Make the inspection report from the log and open it in the browser."""
        folder = Path(self.cfg["folder"])
        try:
            path = self.write_report(folder)
        except FileNotFoundError:
            return self.say("No inspections logged yet", True)
        except (OSError, KeyError) as e:
            return self.say(f"Could not create the report: {e}", True, 10)
        self.record("Report made", path.name)
        try:
            paths.open_path(path)
        except OSError as e:
            self.say(f"The report is saved, but it did not open: {e}", True, 10)

    @staticmethod
    def write_report(folder):
        """Write inspection_report.html in folder from inspection_log.csv in the same folder. Returns its path.

        The page has one card per logged part, newest first, with the picture, the result and
        the notes. The pictures are linked by file name, so the page must stay in the folder
        of the pictures. All text from the log goes through html.escape, and the file names
        through URL quoting, so a part name or note cannot break the page.
        Raises FileNotFoundError when there is no log yet.
        """
        with open(folder / "inspection_log.csv", newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:                    # a line that a person changed can have fewer values
            r.update({k: r.get(k) or "" for k in ("time", "part", "result", "notes")},
                     picture=analysis.report_picture(r.get("picture")))
        cards = "".join(
            f'<article><a href="{urllib.parse.quote(r["picture"])}"><img src="{urllib.parse.quote(r["picture"])}" '
            f'loading="lazy" alt=""></a><h2>{html.escape(r["part"])}</h2>'
            f'<b style="color:{themes.RESULTS.get(r["result"], themes.RESULTS["CHECK"])}">'
            f'{html.escape(r["result"])}</b> '
            f'<small>{html.escape(r["time"])}</small><p>{html.escape(r["notes"])}</p></article>'
            for r in reversed(rows))
        n = {k: sum(r["result"] == k for r in rows) for k in ("PASS", "FAIL", "CHECK")}
        out = folder / "inspection_report.html"
        out.write_text(
            '<!doctype html><meta charset="utf-8"><title>Inspection report</title><style>'
            f"body{{font:15px Segoe UI,sans-serif;margin:32px;color:{themes.REPORT_TEXT}}}main{{display:grid;gap:20px;"
            "grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}"
            f"article{{border:1px solid {themes.REPORT_LINE};"
            "padding:12px;break-inside:avoid}img{width:100%}h2{font-size:17px;margin:8px 0 2px}"
            "p{white-space:pre-wrap}</style><h1>Inspection report</h1>"
            f"<p>{len(rows)} inspected: {n['PASS']} pass, {n['FAIL']} fail, {n['CHECK']} to check</p>"
            f"<main>{cards}</main>", "utf-8")
        return out

    # ---- projects
    # A project is one file that holds the settings and all captures (see microview/project.py).
    # The app itself keeps working on normal files. While a project is open:
    #   - The capture folder (cfg["folder"]) is the work folder of the project, a folder in the
    #     temporary folder. Snapshots, videos and the inspection log are written there as usual.
    #   - slow_update() calls project_sync() every few seconds. It copies new and changed
    #     files from the work folder into the project file, on the file-work thread.
    #   - The settings are split in two, see save_settings().
    # All reads and writes of the project file that can take long run on the file-work thread.
    def capturing(self):
        """Return True while a recording, a time-lapse, a focus stack or live stitching runs.

        A project cannot be opened or closed then, because the capture folder would change
        under the running capture.
        """
        return (self.eng.writer is not None or bool(self.lapse) or self.stack is not None
                or self.stitch is not None or self.joining is not None)

    def new_menu(self, parent=None):
        """Return an empty pop-up menu in the colours of the app."""
        return tk.Menu(parent or self.root, tearoff=0, bg=MENU, fg=FG, activebackground=GO,
                       activeforeground=GO_TEXT, disabledforeground=OFF, bd=0)

    def ask_parent(self):
        """The window a dialog about project files belongs to.

        That is the project files window when it is open, or else the main window. A dialog
        with the right parent opens on top of that window and not behind it.
        """
        return self.files_win.win if self.files_win else self.root

    def show_project(self):
        """Show on screen whether a project is open: window title, badge and capture folder line."""
        p = self.project
        self.root.title(f"{p.name}  -  Micro View project" if p else "Micro View")
        text = f"PROJECT   {p.name}" + ("   ●  not saved" if self.unsaved else "") if p else "No project"
        self.proj_lbl.config(text=text, bg=GO if p else PANEL, fg=GO_TEXT if p else DIM)
        self.folder_lbl.config(text=f"Captures go into the project '{p.name}'" if p else self.cfg["folder"])
        if self.files_win:
            self.files_win.fill()

    def banner(self, text, secs=8):
        """A notice over the picture that goes away by itself, or on a click.

        text  the notice. secs: how long it stays.

        Used to make the user aware that a project is open. A new notice replaces an old one.
        """
        old = getattr(self, "banner_lbl", None)
        if old is not None and old.winfo_exists():
            old.destroy()
        b = self.banner_lbl = tk.Label(self.root, text=text, bg=GO, fg=GO_TEXT, justify="center",
                                       font=("Segoe UI Semibold", 11), padx=18, pady=9, cursor="hand2")
        b.place(in_=self.cv, relx=0.5, y=16, anchor="n")
        b.bind("<Button-1>", lambda e: b.destroy())
        self.root.after(int(secs * 1000), lambda: b.winfo_exists() and b.destroy())

    def apply_cfg(self):
        """Push self.cfg into the controls and the camera, after a project brought its own settings.

        This is the reverse of sync_cfg(), plus the settings that sync_cfg() does not need to
        collect (adjustments, orientation, camera). Also used when a project closes and the
        settings of this computer come back. The camera connects again only when the device
        or the resolution really differs.
        """
        c = self.cfg
        self.eng.adj = dict(c["adj"])
        for k, s in self.sliders.items():
            s.set(c["adj"][k])
        self.mode.set(c["adj"]["mode"])
        self.peaking.set(c["adj"]["peaking"])
        self.eng.orient = tuple(c["orient"])
        self.eng.lens = float(c["lens"])
        self.snap_var.set(c["snap"])
        self.alarm.set(f"{c['alarm']:g}")
        self.watch_box.set(f"{c['watch_limit']:g}")
        self.line_up.set(c["line_up"])
        self.sync_line_up()
        self.unit.set(c["unit"] if c["unit"] in UNITS else "mm")
        self.cal_box.config(values=["", *c["cals"]])
        self.cal.set(c["cal"] if c["cal"] in c["cals"] else "")
        self.fmt.set(c["fmt"])
        self.burn_var.set(c["burn"])
        self.clean_var.set(c["clean"])
        self.color.set(c["color"])
        for k, v in self.show.items():
            v.set(c["show"][k])
        self.helper.tips_on.set(c["tips"])
        if (self.dev.get(), self.res.get()) != (c["device"], c["res"]):
            self.dev.set(c["device"])
            self.res.set(c["res"])
            self.cam.configure(c["device"], c["res"])
        self.fit = True
        self.eng.touch()
        self.mark_dirty()

    def project_dir(self):
        """Return the folder where a project dialog starts: the project folder from the settings.

        The folder is made when it is missing. When that fails, the dialog starts in the home folder.
        """
        d = Path(self.cfg["projects"])
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            return str(Path.home())
        return str(d)

    def new_project(self):
        """Ask for a file name, make a new empty project there and open it.

        When no project is open and the capture folder holds pictures or videos, the user
        can take them along. They are then copied into the new project after it has opened.
        """
        if self.capturing():
            return self.say("Stop the recording, time-lapse, focus stack or stitching first", True)
        p = filedialog.asksaveasfilename(title="New project", initialdir=self.project_dir(), initialfile="My project",
                                         defaultextension=PROJECT_EXT,
                                         filetypes=[("Micro View project", "*" + PROJECT_EXT)])
        if not p:
            return
        if self.project and Path(p).resolve() == self.project.path:
            return messagebox.showerror("New project", "That project is open now. Choose another name.")
        folder = Path(self.cfg["folder"])
        loose = [] if self.project or not folder.is_dir() else [
            f for f in folder.glob("*") if f.is_file() and kind_of(f.name) != "Other"]
        take = bool(loose) and messagebox.askyesno(
            "New project", f"Your capture folder has {len(loose)} picture(s) and video(s).\n\n"
                           "Copy them into the new project?")
        try:
            proj = Project(p, create=True)
        except (ProjectError, sqlite3.Error, OSError) as e:
            return messagebox.showerror("New project", f"Could not create the project: {e}")
        self.open_project(p, fresh=proj, then=(lambda: self.project_add(loose)) if take else None)

    def open_project_dialog(self):
        """Ask the user for a project file and open it."""
        p = filedialog.askopenfilename(title="Open project", initialdir=self.project_dir(),
                                       filetypes=[("Micro View project", "*" + PROJECT_EXT), ("All files", "*.*")])
        if p:
            self.open_project(p)

    def open_project(self, path, launch=False, fresh=None, then=None):
        """Open a project file: take over its settings and show its files. launch: reopened at start-up.

        path    the project file.
        launch  True at the start of the app. A failure then shows in the status line only,
                not in a message box that would stop the start.
        fresh   a Project that the caller already made (new_project), to use in place of path.
        then    a function to run on the UI thread after the files of the project are ready.

        The settings hand-over, in order:
        1. Bring self.cfg up to date with the controls and the engine.
        2. Keep a full copy of it in base_cfg. These are the settings of this computer.
           close_project() puts them back, and save_settings() keeps them in the settings file.
        3. Copy the settings of the project over self.cfg, except the LOCAL_KEYS.
        4. Point the capture folder to the work folder of the project, note the project as
           open, and put it first in the list of recent projects (eight at most).
        5. Push the new settings into the controls and save.
        Then, on the file-work thread: write the files of the project into the work folder
        (restore), and take in files that an earlier session left there (sync).
        """
        if self.capturing():
            return self.say("Stop the recording, time-lapse, focus stack or stitching first", True)
        if self.project and Path(path).resolve() == self.project.path:
            return self.say(f"The project '{self.project.name}' is open already")
        try:                              # check the new file first, so a bad one leaves the open project alone
            proj = fresh or Project(path)
        except (ProjectError, sqlite3.Error, OSError) as e:
            if path in self.cfg["recent"]:
                self.cfg["recent"].remove(path)
            if launch:
                self.refresh_gallery()
            msg = f"Could not open the project {Path(path).name}: {e}"
            return self.say(msg, True, 15) if launch else messagebox.showerror("Open project", msg)
        # Close the project that is open now. When it has to stay open, give the new one up.
        if self.project and not self.close_project(quiet=True):
            return proj.close()
        if self.review is not None:
            self.go_live(by_user=False)
        self.sync_cfg()
        self.cfg.update(adj=dict(self.eng.adj), orient=list(self.eng.orient))
        self.base_cfg = copy.deepcopy(self.cfg)       # this computer's own settings, back in use after closing
        self.project = proj
        merge_settings(self.cfg, proj.settings, LOCAL_KEYS)
        path = str(proj.path)
        self.cfg.update(folder=str(proj.work), project=path,
                        recent=[path, *[r for r in self.cfg["recent"] if r != path]][:8])
        self.apply_cfg()
        self.show_project()
        self.save_settings()
        self.log_seen = self.log_last = self.log_state()
        self.record("Project created" if fresh else "Project opened", path)
        self.say(f"Opening the project '{proj.name}'…", secs=120)
        for w in self.gal.winfo_children():           # never leave capture-folder pictures up while the project loads
            w.destroy()
        self.thumbs = []
        tk.Label(self.gal, text="Opening the project…", bg=BG, fg=DIM).pack(side="left", padx=10)

        def work():
            """File-work thread: fill the work folder, take in left-over files, return (count, bytes)."""
            proj.restore()
            proj.sync()
            return proj.stats()

        def done(stats):
            """UI thread: show the files and tell the user. Do nothing when the project was closed meanwhile."""
            if self.project is not proj:
                return
            self.project_changed()
            text = f"Project '{proj.name}' is open: {stats[0]} file(s), {fmt_size(stats[1])}"
            self.say(text, secs=12)
            self.banner(text + ("\nReopened from your last session" if launch else ""))
            if then:
                then()
        self.background(work, done)

    def close_project(self, quiet=False):
        """Save and close the open project. False when it has to stay open.

        quiet  True shows no message at the end (used when another project opens next).

        Returns True when no project is open afterward.

        The steps: save the settings into the project, store the last files, close the file,
        then put the settings of this computer (base_cfg) back in use. From the session with
        the project only the window size, the "tour seen" flag and the list of recent
        projects are kept, because these belong to the computer and can have changed.
        """
        proj = self.project
        if proj is None:
            return True
        if self.capturing():
            self.say("Stop the recording, time-lapse, focus stack or stitching first", True)
            return False
        if not self.ask_save("Close project"):
            return False
        if self.review is not None:
            self.go_live(by_user=False)
        self.log_close()
        self.sync_cfg()
        self.save_settings()
        for win in (self.files_win, self.log_win):
            if win:
                win.close()
        name = proj.name
        # Run the last sync on the file-work thread and wait for it here. The job goes to the
        # end of the queue, so it starts only after all waiting saves are done. Waiting blocks
        # the window for a moment, but the project must not close before its files are stored.
        # The work folder is removed only after a sync without error.
        try:
            self.io.submit(proj.sync).result()        # runs after any picture that is still being saved
            clean = True
        except (sqlite3.Error, OSError):
            log.exception("project sync on close")
            clean = False                             # keep the work folder: it may hold files not stored yet
        proj.close(clear=clean)
        keep = {k: self.cfg[k] for k in ("geometry", "toured", "recent", "microscope", "controls", "camera_names",
                                         "no_effect", "search_engine")}
        base, self.project, self.base_cfg = self.base_cfg, None, None
        self.discard = self.unsaved = False
        self.cfg.clear()
        self.cfg.update(base, **keep, project="")
        self.apply_cfg()
        self.show_project()
        self.save_settings()
        self.refresh_gallery()
        if not quiet:
            self.say(f"Project '{name}' saved and closed", secs=8)
        return True

    def project_sync(self, done=None):
        """Store new and changed files of the work folder in the project, off the UI thread.

        done  an optional function that gets the number of stored files, on the UI thread.

        slow_update() calls this about every four seconds while a project is open, and
        save_project() calls it for "Save now". sync_busy is True from the call until the
        result is back, so slow_update() never starts a second sync while one runs.
        sync_t is the time the last sync ended.
        The video that is being recorded is left out. Its file is not complete yet, and it
        is stored by the first sync after the recording stops.
        """
        proj = self.project
        skip = {self.rec_path} if self.eng.writer is not None else set()
        self.sync_busy = True

        def work():
            """File-work thread: sync, and return the number of stored files. An error counts as 0.

            The error is caught here and not left to background(). So "after" always runs
            and sync_busy cannot stay True for ever.
            """
            try:
                return proj.sync(skip)
            except Exception:
                log.exception("project sync")
                return 0

        def after(n):
            """UI thread: note the end of the sync, and update the files window when files were stored."""
            self.sync_busy, self.sync_t = False, time.time()
            if n and self.files_win:
                self.files_win.fill()
            if done:
                done(n)
        self.background(work, after)

    def project_changed(self):
        """Update the gallery and the files window after the files of the project changed."""
        self.refresh_gallery()
        if self.files_win:
            self.files_win.fill()

    def project_dirty(self, files=True):
        """Return a list of what is not saved in the open project yet. Empty when all is saved.

        files  False checks only the settings. That check is cheap, so the badge uses it
               once a second. True also counts the files of the work folder that are not
               stored yet, which reads the folder.

        The settings count as changed when the values on screen differ from the values in
        the project file. Both sides go through JSON first, so a tuple and a list with the
        same numbers compare as equal.
        """
        proj = self.project
        if proj is None:
            return []
        now, out = self.project_settings(), []
        try:
            if json.loads(json.dumps(now)) != proj.settings:
                out.append("settings (adjustments, calibrations or options)")
            if files:
                n = proj.pending({self.rec_path} if self.eng.writer is not None else set())
                if n:
                    out.append(f"{n} new or changed file(s)")
        except (sqlite3.Error, OSError):
            log.exception("project dirty check")
        return out

    def project_settings(self):
        """Return the settings that belong to the project, with the values that are on screen now."""
        self.sync_cfg()
        orient = self.eng.orient if self.review is None else self.live_orient
        return {k: v for k, v in {**self.cfg, "adj": self.eng.adj, "orient": list(orient)}.items()
                if k not in LOCAL_KEYS}

    def ask_save(self, title):
        """Warn about unsaved changes before the project closes. False when the user cancels.

        Yes saves the changes as usual. No sets self.discard, so save_settings() leaves the
        settings in the project as they were. Pictures and videos are always stored: a
        capture must never get lost because of this question.
        """
        dirty = self.project_dirty()
        if not dirty:
            return True
        ans = messagebox.askyesnocancel(
            title, f"The project '{self.project.name}' has changes that are not saved:\n\n"
            + "\n".join(f"   •  {d}" for d in dirty)
            + "\n\nSave the changes before you close?\n\n"
              "Yes saves them. No closes without saving the settings. "
              "New pictures and videos are always kept in the project.", icon="warning", parent=self.root)
        if ans is None:
            return False
        self.discard = not ans
        return True

    def save_project(self):
        """Project menu, "Save now": write the settings and the new files into the project at once.

        The project also saves by itself (see project_sync), so this is only for a user who
        wants to be sure.
        """
        self.sync_cfg()
        self.save_settings()
        name = self.project.name
        self.log_settings(now=True)       # before the entry "saved", so the log has the right order
        self.record("Project saved")
        self.project_sync(lambda n: self.say(f"Project '{name}' saved"))

    def copy_project(self):
        """Project menu, "Save a copy": write a complete copy of the project to another file.

        The open project stays the open one. The copy is made on the file-work thread, after
        a sync, so it also holds the newest files.
        """
        proj = self.project
        p = filedialog.asksaveasfilename(title="Save a copy of the project", initialdir=str(proj.path.parent),
                                         initialfile=f"{proj.path.stem} copy", defaultextension=PROJECT_EXT,
                                         filetypes=[("Micro View project", "*" + PROJECT_EXT)])
        if not p:
            return
        if Path(p).resolve() == proj.path:
            return messagebox.showerror("Save a copy", "Choose another name. That is the open project itself.")
        self.sync_cfg()
        self.save_settings()
        self.say("Saving a copy…", secs=120)

        def work():
            """File-work thread: take in the newest files, write the copy, and note it in the log of the original."""
            proj.sync()
            proj.backup(p)
            self.write_log(proj, "Copy saved", p)
        self.background(work, lambda _: self.say(f"Copy saved as {Path(p).name}", secs=8))

    def rename_project(self):
        """Ask for a new name for the project. The name is stored in the project. The file name stays."""
        n = simpledialog.askstring("Rename project", "Project name:", initialvalue=self.project.name,
                                   parent=self.root)
        if n and n.strip():
            self.record("Project renamed", f"{self.project.name} → {n.strip()}")
            self.project.set("name", n.strip())
            self.show_project()

    def project_notes(self):
        """Open a window to read and edit the notes of the project. It also shows the creation date and the path."""
        proj = self.project
        win = tk.Toplevel(self.root, bg=PANEL, padx=12, pady=10)
        win.title(f"Notes - {proj.name}")
        win.transient(self.root)
        ttk.Label(win, text=f"Created {proj.get('created')}\n{proj.path}", style="Dim.TLabel",
                  justify="left").pack(anchor="w")
        t = tk.Text(win, width=64, height=14, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", wrap="word",
                    font=("Segoe UI", 10))
        t.pack(fill="both", expand=True, pady=8)
        t.insert("1.0", proj.get("notes"))

        def save():
            """Store the notes and close the window. Skip the store when that project is not open any more."""
            if self.project is proj:
                proj.set("notes", t.get("1.0", "end").strip())
                self.record("Project notes changed")
                self.say("Project notes saved")
            win.destroy()
        bf = ttk.Frame(win)
        bf.pack(fill="x")
        ttk.Button(bf, text="Cancel", command=win.destroy, takefocus=0).pack(side="right", padx=1)
        ttk.Button(bf, text="Save", command=save, style="Go.TButton", takefocus=0).pack(side="right", padx=1)
        t.focus_set()

    def project_add(self, paths=None):
        """Import files into the project. Asks which ones when none are given.

        paths  the files to copy in. The source files are not changed. The copy runs on the
               file-work thread.
        """
        proj = self.project
        if proj is None:
            return
        paths = paths or filedialog.askopenfilenames(title="Add files to the project", parent=self.ask_parent())
        if not paths:
            return
        self.say(f"Adding {len(paths)} file(s)…", secs=120)

        def done(names):
            """UI thread: show the new files and report how many were added."""
            self.project_changed()
            self.say(f"Added {len(names)} file(s) to the project", secs=8)

        def work():
            """File-work thread: copy the files in, and note their names in the log."""
            names = proj.add(paths)
            self.write_log(proj, "Files added", f"{len(names)}: {', '.join(names)}")
            return names
        self.background(work, done)

    def project_export(self, names=None):
        """Copy files out of the project to a folder. All files when none are given.

        names  the names of the files inside the project.

        The work runs on the file-work thread. A sync goes first, so a file that was just
        captured is exported in its newest state. Existing files in the folder are never
        written over.
        """
        proj = self.project
        names = names or [f["name"] for f in proj.files()]
        if not names:
            return self.say("The project has no files yet", True)
        d = filedialog.askdirectory(title=f"Export {len(names)} file(s) to a folder", parent=self.ask_parent())
        if not d:
            return
        self.say("Exporting…", secs=120)

        def work():
            """File-work thread: export the files in their newest state, and note it in the log."""
            proj.sync()
            n = proj.export(names, d)
            self.write_log(proj, "Files exported", f"{n} to {d}: {', '.join(names)}")
            return n
        self.background(work, lambda n: self.say(f"Exported {n} file(s) to {d}", secs=8))

    def project_delete(self, names):
        """Delete files from the project and from its work folder, after the user confirms.

        names  the names of the files inside the project. This cannot be undone.
        """
        proj = self.project
        what = names[0] if len(names) == 1 else f"{len(names)} files"
        if not messagebox.askyesno("Delete from project", f"Delete {what} from the project?\n\nThis cannot be undone. "
                                   "Export first if you need a copy.", icon="warning", default="no",
                                   parent=self.ask_parent()):
            return
        if self.review is not None:       # the picture on screen may be one of them
            self.go_live(by_user=False)

        def done(failed):
            """UI thread: update the lists and report. failed holds the names that could not be deleted."""
            self.project_changed()
            if failed:
                self.say(f"{len(failed)} file(s) are open in another program and were kept", True, 10)
            else:
                self.say(f"Deleted {what} from the project")

        def work():
            """File-work thread: delete the files, and note the deleted ones in the log."""
            failed = proj.delete(names)
            gone = [n for n in names if n not in failed]
            if gone:
                self.write_log(proj, "Files deleted", f"{len(gone)}: {', '.join(gone)}")
            return failed
        self.background(work, done)

    def project_open_file(self, name):
        """Open one file of the project: a picture in the app for review, any other file in its standard program.

        "Open" can also start a program or a script, and the project can come from another
        person. So the app asks first, except for a video and for a type in DOCUMENTS.
        """
        path = self.project.work / name
        if kind_of(name) == "Picture":
            return self.open_image(path)
        if kind_of(name) != "Video" and path.suffix.lower() not in DOCUMENTS and not messagebox.askyesno(
                "Open project file", f"Open {name}?\n\nThis type of file can hold a program. Open it only when "
                "you know where it comes from.", icon="warning", default="no", parent=self.ask_parent()):
            return
        try:
            paths.open_path(path)
        except OSError as e:
            return self.say(str(e), True)
        self.record("File opened", name)

    # The log of the project: who did what, and when (see microview/actionlog.py).
    #   record()        for an action on the UI thread. Most functions call it when the action is done.
    #   write_log()     for the end of a job on the file-work thread.
    #   log_settings()  finds changed settings by itself, so no slider or box needs a call.
    # An action that only changes the view (zoom, move, another tab) has no entry.
    def record(self, action, detail=""):
        """Note an action of the user in the log of the open project. Without a project this does nothing.

        The entry gets the time of this call. The file-work thread writes it, because the
        project file can be busy with a large video, and the window must not wait for that.
        """
        if self.project is not None:
            self.io.submit(self.write_log, self.project, action, detail, datetime.now())

    def write_log(self, proj, action, detail="", when=None):
        """File-work thread: write one entry in the log of the project proj. None means: no project.

        when  the time of the action, or None for now.

        A log that cannot be written must not stop the work of the user. The app then tells
        the user one time, and the details go into the log file of the app.
        """
        if proj is None:
            return
        try:
            proj.add_log(actionlog.entry(self.user, action, detail, when))
        except sqlite3.Error:
            log.exception("project log")
            if not self.log_failed:
                self.log_failed = True
                self.uiq.put(lambda: self.say("The project log could not be written, so an action is missing in it. "
                                              f"{paths.LOG_NAME} has the details", True, 12))
        else:
            self.log_failed, self.log_new = False, True

    def log_state(self):
        """Return all settings that the project log follows, in the form that JSON gives.

        These are the settings of the project, plus what the user can change for this computer
        only (the controls and the names of the cameras) and the compare mode.
        """
        state = {**self.project_settings(), "compare": self.cmp.get(),
                 **{k: self.cfg[k] for k in ("controls", "camera_names")}}
        return json.loads(json.dumps(state))

    def log_settings(self, now=False):
        """Note the changed settings in the project log. slow_update() calls this.

        A slider gives many values while it moves. So a change goes into the log when it stayed
        the same for one second, as one entry from the old to the new value.
        now  True does not wait. Used before the project is saved or closed.
        """
        if self.project is None or self.log_seen is None or not now and time.time() - self.log_t < 1:
            return
        self.log_t, before, self.log_last = time.time(), self.log_last, self.log_state()
        if self.log_last != self.log_seen and (now or self.log_last == before):
            for action, detail in actionlog.changes(self.log_seen, self.log_last):
                self.record(action, detail)
            self.log_seen = self.log_last

    def log_close(self):
        """Write the last entries before the project closes: the last changed settings, and the end."""
        self.log_settings(now=True)
        self.record("Project closed", "The changed settings were not saved" if self.discard else "")
        self.log_seen = self.log_last = None

    def project_log(self):
        """Open the window with the log of the project, or bring it to the front when it is open."""
        if self.log_win:
            self.log_win.win.lift()
        else:
            self.log_win = ProjectLog(self)

    def project_files(self):
        """Open the window with the files of the project, or bring it to the front when it is open."""
        if self.project is None:
            return self.say("Create or open a project first", True)
        if self.files_win:
            self.files_win.win.lift()
        else:
            self.files_win = ProjectFiles(self)

    def project_menu(self):
        """Show the Project menu under the Project button.

        New, Open and the recent projects always work. The other entries need an open
        project and are grey without one. The recent list leaves out the open project.
        """
        m, on = self.new_menu(), "normal" if self.project else "disabled"
        m.add_command(label="New project…", command=self.new_project)
        m.add_command(label="Open project…", command=self.open_project_dialog)
        recent = [r for r in self.cfg["recent"] if not self.project or Path(r) != self.project.path]
        if recent:
            sub = self.new_menu(m)
            for r in recent:
                sub.add_command(label=f"{Path(r).stem}    ({Path(r).parent})", command=lambda r=r: self.open_project(r))
            m.add_cascade(label="Recent projects", menu=sub)
        for item in (None, ("Project files…", self.project_files), ("Add files…", self.project_add),
                     ("Export all files…", self.project_export), None, ("Save now", self.save_project),
                     ("Save a copy…", self.copy_project), ("Rename…", self.rename_project),
                     ("Notes…", self.project_notes), ("Project log…", self.project_log), None,
                     ("Close project", self.close_project)):
            if item is None:
                m.add_separator()
            else:
                m.add_command(label=item[0], command=item[1], state=on)
        m.add_separator()
        m.add_command(label="File locations…", command=self.locations)
        sub = self.new_menu(m)
        now = tk.StringVar(value=self.cfg["theme"])
        for name in themes.choices():
            # set_theme() removes all widgets, and this menu is one of them. Tk crashes when a
            # menu is removed while its own command still runs. So the change waits until
            # the menu has closed.
            sub.add_radiobutton(label=name, value=name, variable=now, selectcolor=FG,
                                command=lambda name=name: self.root.after(80, self.set_theme, name))
        m.theme_var = now                 # keep the variable alive as long as the menu
        m.add_cascade(label="Theme", menu=sub)
        m.tk_popup(self.proj_btn.winfo_rootx(), self.proj_btn.winfo_rooty() + self.proj_btn.winfo_height())

    def gallery_menu(self, e, p):
        """Right-click on a gallery picture with the path p.

        Without a project: show the file in the file manager at once. With a project: show
        a menu to open, export or delete the file, or to show it in the file manager.
        """
        if self.project is None:
            return self.reveal(p)
        name = p.relative_to(self.project.work).as_posix()
        m = self.new_menu()
        m.add_command(label="Open", command=lambda: self.open_image(p))
        m.add_command(label="Export…", command=lambda: self.project_export([name]))
        m.add_command(label="Delete from project", command=lambda: self.project_delete([name]))
        m.add_command(label="Show the file", command=lambda: self.reveal(p))
        m.tk_popup(e.x_root, e.y_root)

    # ---- compare
    def set_ref(self):
        """Use the picture in view (with its adjustments) as the reference. Starts Split mode when comparing is off."""
        if self.eng.unmoved is not None:
            if self.eng.areas and not messagebox.askyesno(
                    "New reference", "Keep the marked areas?\n\nKeep them only when the new reference part is in "
                    "the same position as the old one.", parent=self.root):
                self.set_areas([])
            self.eng.ref = self.eng.unmoved
            self.ref_lbl.config(text="Reference: captured " + datetime.now().strftime("%H:%M:%S"))
            if self.cmp.get() == "Off":
                self.cmp.set("Split")
            self.sync_cmp()
            self.record("Reference set", "The picture in view")

    def load_ref(self):
        """Ask for a picture file and use it as the reference."""
        p = filedialog.askopenfilename(initialdir=self.cfg["folder"], filetypes=[("Pictures", "*.png *.jpg *.jpeg")])
        if not p:
            return
        try:
            ref = load_image(p)[0]
        except Exception as e:
            return self.say(f"Can't open that picture: {e}", True)
        self.eng.ref = ref
        self.set_areas(load_areas(p, ref.shape[1::-1]))
        self.ref_lbl.config(text=f"Reference: {Path(p).name}")
        self.sync_cmp()
        self.record("Reference set", p)

    def clear_ref(self):
        """Drop the reference and switch comparing off."""
        if self.eng.ref is not None:
            self.record("Reference removed")
        self.cmp.set("Off")
        self.eng.ref = None
        self.ref_lbl.config(text="No reference set")
        self.set_areas([])
        self.sync_cmp()

    def save_ref(self):
        """Save the reference as a picture. Its areas are stored inside the file, see load_areas()."""
        if self.eng.ref is None:
            return self.say("Set a reference first", True)
        p = filedialog.asksaveasfilename(parent=self.root, initialdir=self.cfg["folder"], defaultextension=".png",
                                         filetypes=[("PNG picture", "*.png")], title="Save the reference")
        if not p:
            return
        p = Path(p).with_suffix(".png")
        try:
            save_image(p, self.eng.ref, {"mm_per_px": self.mmpp(), "areas": self.eng.areas})
        except OSError as e:
            return self.say(f"Could not save the reference: {e}", True, 10)
        self.ref_lbl.config(text=f"Reference: {p.name}")
        self.say(f"Reference saved with {len(self.eng.areas)} area(s)")
        self.record("Reference saved", f"{p}, {len(self.eng.areas)} area(s)")

    # ---- the areas of the reference
    # Each area is a dict with "name", "limit" (percent) and "box" (x0, y0, x1, y1 in pixels of
    # the reference). The engine gets a new list for each change, never a changed one.
    def set_areas(self, areas):
        """Use a new list of areas."""
        self.eng.areas = areas
        self.eng.touch()
        self.fill_areas()

    def fill_areas(self):
        """Show the areas in the list of the Compare tab. show_areas() adds the values."""
        self.area_tree.delete(*self.area_tree.get_children())
        for i, a in enumerate(self.eng.areas):
            self.area_tree.insert("", "end", iid=str(i), values=(a["name"], f"{a['limit']:g} %", ""))

    def show_areas(self):
        """Show the last result of each area in the list. slow_update() calls this."""
        for i, (_, r) in enumerate(self.eng.found):
            if self.area_tree.exists(str(i)):
                self.area_tree.set(str(i), "now", area_text(r))
                self.area_tree.item(str(i), tags=("alarm",) if r.alarm else ())

    def add_area(self):
        """Show the reference and let the user drag a box on it. finish_new_area() does the rest."""
        ref = self.eng.ref
        if ref is None:
            return self.say("Set a reference first", True)
        if self.eng.plain is None or ref.shape != self.eng.plain.shape:
            return self.say("The reference has a different size or rotation from this picture", True)
        self.cancel()
        self.special, self.eng.show_ref = "area", True
        self.eng.touch()
        self.say("This is the reference. Drag a box around the part to check. Press Esc to stop", secs=60)

    def finish_new_area(self, p, q):
        """The user dragged a box from p to q on the reference: ask for its name and limit."""
        h, w = self.eng.ref.shape[:2]
        x0, x1 = sorted(min(max(v, 0), w) for v in (p[0], q[0]))
        y0, y1 = sorted(min(max(v, 0), h) for v in (p[1], q[1]))
        self.msg_until = 0
        if x1 - x0 < 8 or y1 - y0 < 8:
            return self.say("This box is too small. Drag a larger one", True)
        a = self.ask_area({"name": f"Area {len(self.eng.areas) + 1}", "limit": 10.0, "box": [x0, y0, x1, y1]})
        self.cancel()
        if a:
            self.set_areas([*self.eng.areas, a])
            self.say("Area added. Click Save reference… to keep it with the reference")
            self.record("Area added", f"{a['name']}: {a['limit']:g} %")

    def ask_area(self, a):
        """Ask for the name and the limit of the area a. Returns a new area, or None when the user cancelled."""
        name = simpledialog.askstring("Area", "Name of the area, for example R5:", initialvalue=a["name"],
                                      parent=self.root)
        if not name or not name.strip():
            return None
        limit = simpledialog.askfloat("Area", "Alarm above this difference, in percent of the area:",
                                      initialvalue=a["limit"], minvalue=0, maxvalue=100, parent=self.root)
        return None if limit is None else {**a, "name": name.strip()[:40], "limit": limit}

    def picked_area(self):
        """Return the number of the area that is selected in the list, or None with a message."""
        s = self.area_tree.selection()
        if not s:
            self.say("Select an area in the list first", True)
        return int(s[0]) if s else None

    def change_area(self):
        """Change the name and the limit of the selected area."""
        i = self.picked_area()
        a = self.ask_area(self.eng.areas[i]) if i is not None else None
        if a:
            self.set_areas([*self.eng.areas[:i], a, *self.eng.areas[i + 1:]])
            self.record("Area changed", f"{a['name']}: {a['limit']:g} %")

    def remove_area(self):
        """Remove the selected area."""
        i = self.picked_area()
        if i is not None:
            self.record("Area removed", self.eng.areas[i]["name"])
            self.set_areas([*self.eng.areas[:i], *self.eng.areas[i + 1:]])

    def area_items(self):
        """Return the areas as [(colour, shapes)] for mark_items(): green for good, red for an alarm."""
        place, out = self.eng.place, []
        if place is None:
            return out
        for a, r in self.eng.found:
            x0, y0, x1, y1 = a["box"]
            # First the own place of the area, then the place of the whole picture.
            own = np.eye(2, 3) if r.place is None else r.place
            pts = [tuple(map(float, place[:, :2] @ (own[:, :2] @ q + own[:, 2]) + place[:, 2]))
                   for q in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            label = f"{a['name']}  {area_text(r, '  ALARM')}"
            top = min(pts, key=lambda q: q[1])
            out.append((GUIDE_COLOUR if r.pct is None else TOL_OUT if r.alarm else TOL_OK,
                        [("line", [*pts, pts[0]]), ("text", ((pts[0][0] + pts[1][0]) / 2, top[1]), label)]))
        return out

    # ---- window
    def fullscreen(self):
        """Switch full screen on or off (F11). In full screen only the picture is shown.

        On the way back, the canvas is taken out first and packed last again. The other
        parts must be packed before it to get their places, as in build().
        """
        self.helper.end()
        self.is_full = not self.is_full
        self.root.attributes("-fullscreen", self.is_full)
        if self.is_full:
            for w in (self.bar, self.side, self.gal, self.status_line):
                w.pack_forget()
        else:
            self.cv.pack_forget()
            self.bar.pack(fill="x")
            self.status_line.pack(side="bottom", fill="x")
            self.gal.pack(side="bottom", fill="x")
            self.side.pack(side="right", fill="y")
            self.cv.pack(fill="both", expand=True)
        self.set_fit()

    def shortcuts(self):
        """Show the list of mouse and keyboard shortcuts (Help menu)."""
        messagebox.showinfo("Micro View help", HELP)

    def come_front(self):
        """Put the window in front of all others. The user started Micro View a second time."""
        if self.root.state() == "iconic":
            self.root.deiconify()
        self.root.lift()
        # Some systems ignore lift() for a window that is not active. A short time on top of
        # all windows works there too.
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", False))
        if not self.root.tk.call("grab", "current"):          # an open dialog keeps the keyboard
            self.root.focus_force()

    def tick(self):
        """The heartbeat of the UI thread. It runs about every 15 ms until the window closes.

        Each run does, in order:
        1. Run the functions that worker threads put in uiq (results of file work, errors).
        2. Advance a time-lapse, a watch for changes and a focus stack, and keep the video overlay up to date.
        3. Draw the canvas when the engine has a new picture or something else changed.
        4. Every 0.2 s: the slower updates of slow_update().
        An error is logged and shown, and the next tick is always planned. One bad frame
        must not stop the window.
        """
        if self.closing:
            return
        began = time.perf_counter()
        try:
            while True:
                try:
                    self.uiq.get_nowait()()
                except queue.Empty:
                    break
            if self.lapse:
                self.step_lapse()
            if self.watch:
                self.step_watch()
            if self.stack is not None:
                self.step_stack()
            if self.stitch is not None:
                self.step_stitch()
            if self.eng.writer is not None:
                self.update_rec_overlay()
            seq = self.eng.out_seq
            if seq != self.shown_seq or self.dirty:
                self.shown_seq, self.dirty = seq, False
                self.render()
            if time.time() - getattr(self, "slow_t", 0) > 0.2:
                self.slow_t = time.time()
                self.slow_update()
        except Exception:
            log.exception("update")
            self.say(f"Something went wrong (details in {paths.LOG_NAME}: Project > File locations)", True)
        # The work of this call is a part of the 15 ms. The window always gets 2 ms for clicks and keys.
        self.root.after(max(2, 15 - int(1000 * (time.perf_counter() - began))), self.tick)

    def slow_update(self):
        """The updates that do not need to run for every frame. tick() calls this five times a second.

        In order: the frame rate, the focus meter, the histogram, the calibration line of the Measure tab,
        the recording time on the button, the periodic project sync, and last the status
        line. The status line is left alone while a message from say() is still showing.
        Before all that: come to the front when the user started Micro View a second time, and
        the question and the memory for the camera.
        """
        if self.only.asked():
            self.come_front()
        self.remember_camera()
        self.ask_camera()
        if self.controls_win:
            self.controls_win.follow()
        e = self.eng
        cam = self.cam
        self.fps_lbl.config(text=fps_text(cam.connected, cam.fps, time.time() - cam.seen),
                            foreground=FG if cam.connected else DIM)
        # Focus meter. The score has no fixed top value, so the bar shows the score as a
        # share of the best score seen (focus_peak). The peak fades slowly (0.2 % per call),
        # so the bar adapts to a new part without a click on it.
        self.focus_peak = max(self.focus_peak * 0.998, e.focus, 1.0)
        frac = min(1.0, e.focus / self.focus_peak)
        self.focus_cv.delete("all")
        self.focus_cv.create_rectangle(0, 0, 150 * frac, 14, width=0,
                                       fill=ACC if frac > 0.85 else HALF_SHARP if frac > 0.5 else DANGER)
        # Histogram: one line per colour, drawn only while the Image tab is in view. The
        # height is scaled to the highest bar. The first and the last bar are left out of that
        # scaling, because a picture with pure black or white areas would flatten all the rest.
        if e.hist and self.hist_cv.winfo_ismapped():
            self.hist_cv.delete("all")
            w, top = self.hist_cv.winfo_width(), max(float(h[1:-1].max()) for h in e.hist) or 1
            for h, col in zip(e.hist, HIST_COLOURS):
                self.hist_cv.create_line(*[c for i, v in enumerate(h) for c in
                                           (i * w / 63, 78 - 74 * min(1, float(v) / top))], fill=col)
        m = self.mmpp()
        problem = "" if self.review is not None else self.cal_problem()
        note = "" if self.review is not None else self.cfg["cals"].get(self.cal.get(), {}).get("note")
        self.cal_info.config(text=(
            f"1 mm = {1 / m:.0f} px" + (f"    Note: {note}" if note else "") if m else
            problem or "Not calibrated: sizes show in pixels") + ("    Lens correction is on" if e.lens else ""),
            foreground=WARN if problem else DIM)
        old = self.review is None and self.cal_state() == "unknown"
        if old != bool(self.adopt_row.winfo_manager()):
            if old:
                self.adopt_row.pack(fill="x", pady=2, after=self.cal_row)
            else:
                self.adopt_row.pack_forget()
        # The Measure tab can be out of view. So also tell the user in the status line, one time
        # for each new problem, when there is a picture to measure.
        if problem != self.cal_seen and (not problem or self.cam_ident()[0]):
            self.cal_seen = problem
            if problem:
                self.say(problem, True, secs=12)
        d, limit = e.diff, self.alarm_limit()
        over = d is not None and limit is not None and d > limit
        bad = [a["name"] for a, r in e.found if r.alarm]
        text = "" if d is None else f"Difference to the reference: {d:.1f} %" + ("   ALARM" if over else "")
        if e.match is False:
            text = "This picture does not fit the reference, so it is not compared. Move the part nearer to the " \
                   "position of the reference part."
        self.diff_lbl.config(text=text + (f"\nALARM in: {', '.join(bad)}" if bad else ""),
                             foreground=DANGER if over or bad else WARN if e.match is False else DIM)
        self.show_areas()
        if self.eng.writer is not None:
            t = int(time.time() - self.eng.rec_t0)
            self.rec_btn.config(text=f"Stop {t // 60}:{t % 60:02d}")
        # Periodic project sync: at most one at a time, and four seconds after the last one
        # ended. So a capture is in the project file a few seconds after it was made.
        # Keep the "not saved" mark of the badge right.
        if self.project and not self.sync_busy and time.time() - self.unsaved_t > 1:
            self.unsaved_t = time.time()
            unsaved = bool(self.project_dirty(files=False))
            if unsaved != self.unsaved:
                self.unsaved = unsaved
                self.show_project()
        self.log_settings()
        if self.log_win and self.log_new:
            self.log_new = False
            self.log_win.fill()
        if self.project and not self.sync_busy and time.time() - self.sync_t > 4:
            self.project_sync()           # keep the project file up to date with new captures
        # Show the size in use when the camera does not have the wanted one. The setting keeps
        # the wanted size, so it comes back with a camera that has it.
        using = self.cam.using
        if using and using != self.res.get():
            self.res.set(using)
        if time.time() < self.msg_until:
            return
        good = self.cam.connected
        text = f"Viewing {self.review}" if self.review is not None else self.cam.status
        if self.review is None and e.still is not None:
            text = "Frozen. Press Space for live"
        elif self.review is not None:
            text += "    Press L for live"
        text += f"    Zoom {self.scale * 100:.0f}%"
        w, h = self.size()
        if self.cursor and 0 <= self.cursor[0] < w and 0 <= self.cursor[1] < h:
            x, y = map(int, self.cursor)
            b, g, r = e.out[y, x]
            text += f"    x {x}  y {y}    RGB {r}, {g}, {b}"
        self.status.config(text=text, foreground=FG if good or e.still is not None else WARN)

    def sync_cfg(self):
        """Copy the state of the controls of the Measure and Capture tabs into self.cfg.

        These controls keep their value in Tk variables only. Call this before the settings
        are saved or copied. The other settings are written to cfg at the moment they change,
        or collected by save_settings() (adjustments, orientation, window size).
        """
        self.cfg.update(unit=self.unit.get(), cal=self.cal.get(), fmt=self.fmt.get(), burn=self.burn_var.get(),
                        clean=self.clean_var.get(), color=self.color.get(), snap=self.snap_var.get(),
                        line_up=self.line_up.get(), alarm=self.alarm_limit() or self.cfg["alarm"], lens=self.eng.lens,
                        watch_limit=watch.read_limit(self.watch_box.get()) or self.cfg["watch_limit"],
                        show={k: v.get() for k, v in self.show.items()})

    def close(self):
        """The user closed the window: save everything, stop the threads and end the app.

        The order matters:
        1. Save the settings while the window still has its size.
        2. Hide the window, so the app looks closed while the rest finishes.
        3. Stop the engine thread first, then close a recording. The engine must not write
           a frame into a video file that is being closed.
        4. Wait for the file-work thread, so every picture that is still waiting is saved.
        5. Store the last files in the open project and close it. The project stays noted
           as open in the settings, so it comes back at the next start. The work folder
           is kept.
        6. Wait a short time for the camera thread, then destroy the window.
        """
        if self.project and not self.ask_save("Close Micro View"):
            return                        # the user cancelled: stay open
        self.closing = True
        if self.project:
            if self.eng.writer is not None:            # step 3 closes this video
                self.record("Video saved", self.rec_path.name)
            self.log_close()
        self.helper.hide_tip()
        if self.is_full:
            self.root.attributes("-fullscreen", False)
        self.sync_cfg()
        self.save_settings()
        self.root.withdraw()
        self.eng.quit.set()
        self.cam.quit.set()
        self.eng.join(3)
        self.eng.stop_rec()
        self.io.shutdown(wait=True)       # let pending pictures finish saving
        if self.project:
            try:
                self.project.sync()
            except (sqlite3.Error, OSError):
                log.exception("last project sync")
            self.project.close()
        self.cam.join(4)
        self.root.destroy()


class CameraControls:
    """The window with the controls of the connected camera. App.controls_win points to the open window.

    It shows only the controls that the camera has and that change its picture. It names the
    other ones in a note. It stays open next to the live picture, so the user sees each change.
    follow() keeps it right: it runs five times a second. All methods run on the
    UI thread, and Camera.set_controls() passes the changes on.
    """

    def __init__(self, app):
        """Open the window. app is the App."""
        self.app, self.cam = app, app.cam
        self.shown, self.seen, self.rows = None, None, {}
        self.win = tk.Toplevel(app.root, bg=PANEL, padx=14, pady=12)
        self.win.title("Camera controls")
        self.win.transient(app.root)
        self.win.resizable(False, False)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        # At the top left of the picture, so it hides as little as possible.
        self.win.geometry(f"+{app.cv.winfo_rootx() + 12}+{app.cv.winfo_rooty() + 12}")
        self.box = ttk.Frame(self.win)
        self.box.pack(fill="both")
        self.follow()

    def close(self):
        """Close the window and save the values that the user set."""
        self.app.controls_win = None
        self.app.save_settings()
        self.win.destroy()

    def follow(self):
        """Build the window again for a different camera, and show the values that the camera has now."""
        c = self.cam.controls if self.cam.connected else {}
        key = (self.cam.connected, self.cam.source[0], tuple(c), tuple(self.cam.dead))
        if key != self.shown:
            self.shown, self.seen = key, None
            self.build(c)
        if c is self.seen:
            return
        # While the user holds a slider, it stays as it is. Then look again after that.
        self.seen = None if any("pressed" in row[0].state() for row in self.rows.values()) else c
        for name, (scale, auto, value) in self.rows.items():
            now, fixed = c[name], name in self.cam.ignored
            auto.set(now["auto"])
            # Do not pull the slider away from the mouse of the user.
            if "pressed" not in scale.state():
                scale.state(["disabled" if now["auto"] or fixed else "!disabled"])
                scale.configure(value=now["value"])
                value.config(text="automatic" if now["auto"] else "only the camera sets this" if fixed
                             else controls.text(name, now, now["value"]))
        kept = self.app.cfg["controls"].get(self.cam.source[0], {})
        for name in list(kept):           # what the camera really took, for the next connection
            if name in self.cam.ignored or name in self.cam.dead:
                del kept[name]
            elif name in c:
                kept[name] = [c[name]["value"], c[name]["auto"]]
        if self.cam.refused:
            names = ", ".join(controls.LABELS[n] for n in self.cam.refused)
            self.app.say(f"The camera did not accept the change: {names}", True, 8)

    def build(self, c):
        """Make one row for each control in c, or a text when there are none. Then the note.

        The note names the controls without effect.
        """
        self.rows = {}
        for w in self.box.winfo_children():
            w.destroy()
        dead = [controls.LABELS[n] for n in self.cam.dead] if self.cam.connected else []
        if not c and not dead:
            ttk.Label(self.box, justify="left", wraplength=320, text=(
                "This camera has no controls that Micro View can set. Use the sliders in the Image tab."
                if self.cam.connected else "No camera is connected.")).pack(anchor="w")
            return
        if dead:
            # The note is last in the window. pack(side="bottom") puts it there before the rows exist.
            self.app.row(self.box, ("Test again", self.test_again)).pack_configure(side="bottom")
            ttk.Label(self.box, justify="left", wraplength=320, style="Dim.TLabel" if c else "TLabel", text=(
                f"This camera lists {' and '.join(dead)}, but a change does not change its picture. "
                "Micro View tested this. Use the sliders in the Image tab.")).pack(
                    side="bottom", anchor="w", pady=(6, 0))
        if not c:
            return
        for name, one in c.items():
            top = ttk.Frame(self.box)
            top.pack(fill="x", pady=(4, 0))
            ttk.Label(top, text=controls.LABELS[name]).pack(side="left")
            value = ttk.Label(top, style="Dim.TLabel")
            value.pack(side="right")
            scale = ttk.Scale(self.box, from_=one["lo"], to=one["hi"], length=320, takefocus=0,
                              command=lambda v, n=name: self.moved(n, float(v)))
            scale.pack(fill="x")
            auto = tk.BooleanVar(value=one["auto"])
            if one["can_auto"]:
                ttk.Checkbutton(self.box, text="Automatic", variable=auto, takefocus=0,
                                command=lambda n=name: self.toggled(n)).pack(anchor="w")
            self.rows[name] = scale, auto, value
            self.app.helper.tip(scale, "control_" + name)
        self.app.row(self.box, ("Camera defaults", self.defaults))

    def send(self, wanted):
        """Pass changes to the camera, and keep them for this camera. wanted: {name: (value, automatic)}."""
        ident = self.cam.source[0]
        kept = self.app.cfg["controls"].setdefault(ident, {})
        for name, (value, auto) in wanted.items():
            if value is None:
                value = self.cam.controls.get(name, {}).get("value", 0)
            kept[name] = [value, auto]
        self.cam.set_controls(wanted)

    def moved(self, name, v):
        """The user moved the slider of a control."""
        c = self.cam.controls.get(name)
        if not c or "disabled" in self.rows[name][0].state():
            return                        # disconnected in the meantime, or automatic
        v = controls.fit(c, v)
        self.rows[name][2].config(text=controls.text(name, c, v))
        if v != self.app.cfg["controls"].get(self.cam.source[0], {}).get(name, [None])[0]:
            self.send({name: (v, False)})

    def toggled(self, name):
        """The user clicked the Automatic box of a control. None keeps the value that the camera uses now."""
        if name in self.cam.controls:
            self.send({name: (None, self.rows[name][1].get())})

    def test_again(self):
        """Test again which controls change the picture, for example with a brighter part under the microscope."""
        self.app.cfg["no_effect"].pop(self.cam.source[0], None)
        self.cam.test_again()
        self.app.say("Testing the controls of the camera…", False, 4)

    def defaults(self):
        """Set the values that the driver gives as the default, and forget the saved ones."""
        c = self.cam.controls
        self.cam.set_controls({n: (one["default"], one["can_auto"]) for n, one in c.items()})
        self.app.cfg["controls"].pop(self.cam.source[0], None)


class ProjectFiles:
    """The window that lists the files of the open project: find, preview, add, export, note and delete.

    The window does not change the project by itself, except for the note of a file. Add,
    export and delete go through the methods of App, which run them on the file-work thread
    and then call fill() to read the list again. App.files_win points to the open window.
    All methods run on the UI thread.

    KINDS maps the choices of the type filter to the "kind" of a file (None means all).
    COLUMNS lists the columns of the table: key of the file dict, heading, width in pixels.
    """
    KINDS = {"All files": None, "Pictures": "Picture", "Videos": "Video", "Other": "Other"}
    COLUMNS = (("name", "Name", 300), ("kind", "Type", 70), ("size", "Size", 80), ("added", "Added", 130),
               ("note", "Note", 170))

    def __init__(self, app):
        """Build the window for the project that is open in app, and fill the list.

        The layout from top to bottom: the search field with the type filter, the table of
        files with the preview on its right, and the row of buttons.
        """
        self.app, self.proj, self.photo = app, app.project, None
        self.order = ("added", True)      # column, newest or largest first
        w = self.win = tk.Toplevel(app.root, bg=PANEL, padx=10, pady=10)
        r = app.root                      # open in the middle of the main window
        w.geometry(f"940x540+{r.winfo_rootx() + max(0, (r.winfo_width() - 940) // 2)}"
                   f"+{r.winfo_rooty() + max(0, (r.winfo_height() - 540) // 3)}")
        w.minsize(720, 380)
        w.transient(app.root)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())

        top = ttk.Frame(w)
        top.pack(fill="x")
        ttk.Label(top, text="Find ").pack(side="left")
        self.find = tk.StringVar()
        ttk.Entry(top, textvariable=self.find, width=26).pack(side="left")
        self.find.trace_add("write", lambda *_: self.fill())
        self.kind = tk.StringVar(value="All files")
        kb = ttk.Combobox(top, textvariable=self.kind, values=list(self.KINDS), state="readonly", width=10,
                          takefocus=0)
        kb.pack(side="left", padx=8)
        kb.bind("<<ComboboxSelected>>", lambda e: self.fill())
        self.info = ttk.Label(top, style="Dim.TLabel")
        self.info.pack(side="right")

        bar = ttk.Frame(w)
        bar.pack(side="bottom", fill="x")
        for t, cmd, s in (("Add files…", app.project_add, "Go.TButton"),
                          ("Export selected…", lambda: self.picked(app.project_export), "TButton"),
                          ("Export all…", app.project_export, "TButton"), ("Open", self.open, "TButton"),
                          ("Note…", self.note, "TButton"),
                          ("Delete", lambda: self.picked(app.project_delete), "Rec.TButton")):
            ttk.Button(bar, text=t, command=cmd, style=s, takefocus=0).pack(side="left", fill="x", expand=True, padx=1)

        side = ttk.Frame(w, width=260)
        side.pack(side="right", fill="y", padx=(10, 0), pady=8)
        side.pack_propagate(False)
        self.pic = tk.Label(side, bg=FIELD, fg=DIM, text="No preview", pady=30)
        self.pic.pack(fill="x")
        self.detail = ttk.Label(side, wraplength=250, justify="left")
        self.detail.pack(anchor="w", pady=8)

        mid = ttk.Frame(w)
        mid.pack(fill="both", expand=True, pady=8)
        self.tree = ttk.Treeview(mid, columns=[c[0] for c in self.COLUMNS], show="headings", selectmode="extended")
        for c, t, width in self.COLUMNS:
            self.tree.heading(c, text=t, anchor="w", command=lambda c=c: self.sort(c))
            self.tree.column(c, width=width, anchor="e" if c == "size" else "w")
        sb = ttk.Scrollbar(mid, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.show)
        self.tree.bind("<Double-Button-1>", lambda e: self.open())
        self.tree.bind("<Delete>", lambda e: self.picked(app.project_delete))
        self.fill()

    def close(self):
        """Close the window and tell the app that it is gone."""
        self.app.files_win = None
        self.win.destroy()

    def sort(self, col):
        """Sort the list by the column col (a click on its heading).

        A second click on the same column turns the order round. A first click on "added"
        or "size" starts with the newest or the largest first, the other columns with A to Z.
        """
        self.order = (col, not self.order[1] if self.order[0] == col else col in ("added", "size"))
        self.fill()

    def fill(self):
        """Read the list again, keeping the search, the order and the selection.

        The search text is looked for in the name and in the note of each file, without
        regard to capitals. The name of a file is also the id of its row in the table, so
        the selection can be put back by name after the rows were made again.
        """
        self.win.title(f"Project files - {self.proj.name}")
        rows = self.proj.files()
        find, kind = self.find.get().lower().strip(), self.KINDS[self.kind.get()]
        shown = [f for f in rows if kind in (None, f["kind"])
                 and (find in f["name"].lower() or find in f["note"].lower())]
        col, newest = self.order
        shown.sort(key=lambda f: f[col] if col == "size" else str(f[col]).lower(), reverse=newest)
        keep = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        for f in shown:
            self.tree.insert("", "end", iid=f["name"], values=(f["name"], f["kind"], fmt_size(f["size"]),
                                                               f["added"][:16], f["note"]))
        self.tree.selection_set([n for n in keep if self.tree.exists(n)])
        self.info.config(text=f"{len(shown)} of {len(rows)} file(s)      "
                              f"{fmt_size(sum(f['size'] for f in rows))} in the project")
        self.show()

    def show(self, _=None):
        """Preview and details of the selected file.

        The preview is the small picture stored in the project, so no file has to be read.
        Videos and other files have no preview. With several files selected, only their
        number is shown. self.photo keeps the picture alive for Tk.
        """
        sel, self.photo = self.tree.selection(), None
        text = f"{len(sel)} files selected" if sel else "Select a file to see it here."
        if len(sel) == 1:
            f = next((f for f in self.proj.files() if f["name"] == sel[0]), None)
            data = self.proj.thumb(sel[0])
            if data:
                try:
                    with open_picture(io.BytesIO(data)) as im:
                        self.photo = ImageTk.PhotoImage(im)
                except OSError:
                    log.warning("the preview of %s cannot be read", sel[0])
            if f:
                text = (f"{f['name']}\n{f['kind']}, {fmt_size(f['size'])}\nAdded {f['added']}"
                        + (f"\n\nNote: {f['note']}" if f["note"] else ""))
        self.pic.config(image=self.photo or "", text="" if self.photo else "No preview",
                        pady=0 if self.photo else 30)
        self.detail.config(text=text)

    def picked(self, action):
        """Call action with the list of selected file names, or ask the user to select files first."""
        names = list(self.tree.selection())
        if names:
            action(names)
        else:
            self.info.config(text="Select one or more files first")

    def open(self):
        """Open the first selected file (the Open button or a double-click)."""
        sel = self.tree.selection()
        if sel:
            self.app.project_open_file(sel[0])

    def note(self):
        """Ask for the note of the one selected file and store it in the project. Cancel changes nothing."""
        sel = self.tree.selection()
        if len(sel) != 1:
            return self.info.config(text="Select one file first")
        old = next((f["note"] for f in self.proj.files() if f["name"] == sel[0]), "")
        text = simpledialog.askstring("Note", f"Note for {sel[0]}:", initialvalue=old, parent=self.win)
        if text is not None:
            self.proj.set_note(sel[0], text.strip())
            self.app.record("Note of a file changed", f"{sel[0]}: {text.strip()}")
            self.fill()


class ProjectLog:
    """The window that lists the actions of the users in the open project: find, select a user, copy, export.

    The window only reads. App writes the entries, and slow_update() calls fill() when there is a
    new one. App.log_win points to the open window. All methods run on the UI thread.

    EVERYONE is the first choice of the user filter. WIDTHS are the widths of the columns of
    actionlog.COLUMNS, in pixels.
    """
    EVERYONE = "All users"
    WIDTHS = 150, 130, 200, 420

    def __init__(self, app):
        """Build the window for the project that is open in app, and fill the list."""
        self.app, self.proj, self.found = app, app.project, []
        w = self.win = tk.Toplevel(app.root, bg=PANEL, padx=10, pady=10)
        r = app.root                      # open in the middle of the main window
        w.geometry(f"940x540+{r.winfo_rootx() + max(0, (r.winfo_width() - 940) // 2)}"
                   f"+{r.winfo_rooty() + max(0, (r.winfo_height() - 540) // 3)}")
        w.minsize(640, 320)
        w.transient(app.root)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())

        top = ttk.Frame(w)
        top.pack(fill="x")
        ttk.Label(top, text="Find ").pack(side="left")
        self.find = tk.StringVar()
        ttk.Entry(top, textvariable=self.find, width=26).pack(side="left")
        self.find.trace_add("write", lambda *_: self.fill())
        self.user = tk.StringVar(value=self.EVERYONE)
        self.user_box = ttk.Combobox(top, textvariable=self.user, state="readonly", width=18, takefocus=0)
        self.user_box.pack(side="left", padx=8)
        self.user_box.bind("<<ComboboxSelected>>", lambda e: self.fill())
        self.info = ttk.Label(top, style="Dim.TLabel")
        self.info.pack(side="right")

        bar = ttk.Frame(w)
        bar.pack(side="bottom", fill="x")
        for t, cmd, s in (("Export log…", self.export, "Go.TButton"), ("Copy selected", self.copy, "TButton"),
                          ("Close", self.close, "TButton")):
            ttk.Button(bar, text=t, command=cmd, style=s, takefocus=0).pack(side="left", fill="x", expand=True, padx=1)

        mid = ttk.Frame(w)
        mid.pack(fill="both", expand=True, pady=8)
        self.tree = ttk.Treeview(mid, columns=actionlog.COLUMNS, show="headings", selectmode="extended")
        for c, width in zip(actionlog.COLUMNS, self.WIDTHS):
            self.tree.heading(c, text=c, anchor="w")
            self.tree.column(c, width=width, anchor="w", stretch=c == "Detail")
        sb = ttk.Scrollbar(mid, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.fill()

    def close(self):
        """Close the window and tell the app that it is gone."""
        self.app.log_win = None
        self.win.destroy()

    def fill(self):
        """Read the log again, and show the entries that fit the search and the user. The newest is at the top.

        The id of a row is the number of the entry, counted from the oldest. New entries do not
        change it, so the selection and the place in the list stay while the log grows.
        """
        self.win.title(f"Project log - {self.proj.name}")
        entries = self.proj.log()
        self.user_box.config(values=[self.EVERYONE, *sorted({e[1] for e in entries}, key=str.lower)])
        user = "" if self.user.get() == self.EVERYONE else self.user.get()
        self.found = actionlog.find(entries, self.find.get(), user)
        number = {id(e): len(entries) - i for i, e in enumerate(entries)}
        keep, place = self.tree.selection(), self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        for e in self.found[:LOG_ROWS]:
            self.tree.insert("", "end", iid=str(number[id(e)]), values=(actionlog.local_time(e[0]), *e[1:]))
        self.tree.selection_set([n for n in keep if self.tree.exists(n)])
        self.tree.yview_moveto(place)
        more = f", the newest {LOG_ROWS} are shown" if len(self.found) > LOG_ROWS else ""
        self.info.config(text=f"{len(self.found)} of {len(entries)} action(s){more}")

    def copy(self):
        """Copy the selected entries to the clipboard, one line for each, with a tab between the columns."""
        rows = [self.tree.item(n, "values") for n in self.tree.selection()]
        if not rows:
            return self.info.config(text="Select one or more actions first")
        self.win.clipboard_clear()
        self.win.clipboard_append("\n".join("\t".join(map(str, r)) for r in rows))
        self.info.config(text=f"Copied {len(rows)} action(s)")

    def export(self):
        """Ask for a file name and write the entries that fit the search and the user to a CSV file."""
        entries = self.found
        if not entries:
            return self.info.config(text="No actions to export")
        p = filedialog.asksaveasfilename(title="Export the log", parent=self.win, defaultextension=".csv",
                                         initialfile=f"{safe_name(self.proj.name) or 'project'}_log",
                                         filetypes=[("Table for a spreadsheet", "*.csv")])
        if not p:
            return
        try:
            actionlog.write_csv(p, entries)
        except OSError as e:
            return messagebox.showerror("Export the log", "The log was not exported. Close the file if it is open in "
                                                          f"a spreadsheet, then try again.\n\n{e}", parent=self.win)
        self.info.config(text=f"Exported {len(entries)} action(s)")
        self.app.record("Log exported", f"{len(entries)} action(s) to {p}")


def self_test(report=None):
    """Check that the program is complete, without a camera and without the main window.

    The installer build runs "MicroView.exe --self-test" to prove that the packed program
    has all its parts: the libraries load, the help guide and the calibration grids are
    there, Tk can make a window, the image functions work, and the parts for a secure
    connection to GitHub (the update check) are there. The test itself uses no network.

    report  a file to write the result to. A program without a console cannot print.
    Returns 0 when all is well, 1 when a part is missing.
    """
    problems = []
    for name, path in (("help guide", help_module.GUIDE), ("icon", ICON),
                       ("metric grid", calibration.FOLDER / "MicroView-calibration-grid-metric.pdf"),
                       ("inch grid", calibration.FOLDER / "MicroView-calibration-grid-inch.pdf")):
        if not Path(path).is_file():
            problems.append(f"missing {name}: {path}")
    try:
        frame = np.random.default_rng(1).integers(0, 255, (240, 320, 3), dtype=np.uint8)
        st = Stitcher()
        for x in range(0, 120, 8):
            st.add(np.roll(frame, -x, axis=1))
        st.finish()
        adjust(frame, dict(DEFAULT_ADJ))
        sqlite3.connect(":memory:").execute("select 1").fetchone()
        import ssl                        # the update check needs it, and a packed program can lack it
        ssl.create_default_context()
        update_module.is_newer("0.0.1")
        root = tk.Tk()
        root.withdraw()
        ImageTk.PhotoImage(Image.fromarray(frame))
        root.destroy()
    except Exception as e:                 # any failure here means a broken build
        problems.append(f"{type(e).__name__}: {e}")
    text = "\n".join(problems) if problems else f"Micro View {__version__}: self-test passed"
    if report:
        Path(report).write_text(text + "\n", "utf-8")
    return 1 if problems else 0


# The message of a second start when the open window does not answer.
ALREADY_OPEN = ("Micro View is already open, but its window does not answer.\n\n"
                "Wait a moment, then start Micro View again. If that does not help, end Micro View "
                "in the task manager of your computer.")


def main():
    """Start the app: set up the log file, make the Tk window, build App and run until the window closes.

    With the argument --self-test the app checks its own parts and ends, see self_test().
    An optional second argument is the file for the result.

    The log file is limited to about 300 KB, with one older file kept.
    A .pyw program has no console. So every error must reach the log file and, when the
    user has to know, a message box.
    """
    global SETTINGS_FILE, LOG_FILE
    if "--self-test" in sys.argv:
        rest = sys.argv[sys.argv.index("--self-test") + 1:]
        sys.exit(self_test(rest[0] if rest else None))
    moved = paths.migrate()               # settings of an older version, from the program folder
    SETTINGS_FILE, LOG_FILE = paths.settings_file(), paths.log_file()
    # This comes before the log file is opened, because two programs cannot share it.
    only = single.OneWindow(SETTINGS_FILE.parent)
    found = only.start()
    if found == single.SHOWN:
        return
    if found == single.BUSY:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Micro View", ALREADY_OPEN, parent=root)
        root.destroy()
        return
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=300_000, backupCount=1, encoding="utf-8")
    except OSError:                       # the data folder cannot be written: run without a log file
        handler = logging.NullHandler()
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s")
    if moved:
        log.info("settings copied from %s to %s", paths.OLD_SETTINGS, SETTINGS_FILE)
    # Tell Windows that the app handles screen scaling itself. Without this, Windows
    # stretches the window on a scaled screen, and the picture and the text look blurred.
    # Older Windows versions and other systems do not have the call.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    # The window icon. Windows takes the .ico file for the title bar and the taskbar, the
    # other systems take the PNG picture. A system that refuses the icon keeps the Tk one.
    try:
        if os.name == "nt":
            root.iconbitmap(default=str(ICON))
        else:
            root.iconphoto(True, tk.PhotoImage(file=str(ICON.with_suffix(".png"))))
    except tk.TclError:
        pass

    def failed(*exc):
        """Tk calls this for an error in a button or event handler: log it and tell the user.

        exc is (type, value, traceback). Without this function Tk only prints the error to
        a console that the app does not have.
        """
        log.error("ui", exc_info=exc)
        messagebox.showerror("Micro View", f"{exc[1]}\n\nDetails are in the log file:\n{LOG_FILE}")
    root.report_callback_exception = failed
    try:
        app = App(root, only=only)
    except Exception as e:
        log.exception("startup")
        messagebox.showerror("Micro View", f"Could not start: {e}")
        sys.exit(1)
    root.mainloop()
    app.only.release()                    # an update can wait for this to start the app again


if __name__ == "__main__":
    main()
