"""Tooltips with moving pictures, the guided tour and the Help menu for Micro View.

Demos.frame() draws every animation. The tooltips, the tour and the pictures in
docs/guide.html all come from it, so they always match each other.

How this file fits with the other files
    microview/app.py   the app. It makes one Help object and calls it for every control
                     (tip), for the Tour and Help buttons (start, menu) and for F1 (f1).
    This file        cannot import microview/app.py, which is the start script. So the app
                     hands over its own functions and constants in one object, named
                     "core" here (stored as Demos.c). The animations call the real
                     adjust(), primitives(), compare() and so on through it. A tip
                     therefore always shows what the app really does.
    docs/guide.html  the guide that opens in the browser. Its sections have the ids
                     that anchor() and Help.topic() make.

Main parts, in order
    1. Sample picture  sample_scene() draws a small circuit board with a ruler. The
                       animations use it when there is no camera picture, or when an
                       animation needs something that is on the board.
    2. Drawing helpers _ease, _wave, _label, _cursor, _view, and the mouse paths (PATHS).
    3. Demos           makes one frame of any animation: Demos.frame(name, t).
    4. TIPS and TOUR   the texts of the tooltips and the steps of the guided tour.
    5. Help            the user interface: tooltips, the tour, the Help menu and F1.

An animation is a function of time. t runs from 0 to 1 over one loop of about four
seconds, and a frame is W x H pixels. Nothing is stored between frames, so any frame can
be drawn at any time.

Everything in this file runs on the UI thread.

Author: David Libby
"""
import math
import re
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import cv2
import numpy as np
from PIL import Image, ImageTk

from . import __version__, paths, themes

def anchor(key):
    """Id of a control's entry in the guide.

    key is the key of the control in TIPS. The id is "c-" plus the key in lower case, with
    each run of other characters as one "-". For example "Pick white…" gives "c-pick-white".
    The guide must use the same ids, or F1 opens the guide at its top.
    """
    return "c-" + re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")


GUIDE = Path(__file__).resolve().parent.parent / "docs" / "guide.html"
W, H = 260, 146                           # animation size
MM = 0.1                                  # the sample board is 26 mm wide
YELLOW = themes.MARKS[0]
# Colours of the tip and tour cards: background, border, text, dim text and titles.
_FIRST = themes.colours(themes.DEFAULT)
CARD, EDGE, FG, DIM, ACC = (_FIRST[k] for k in ("PANEL", "ACC", "FG", "DIM", "ACC"))
# The colour of a selected menu line and its text. NOW is for the "do this now" line of a tip,
# and for the frame that the tour puts around a control.
# The app sets all of these again when the user chooses another theme (use_theme in app.py).
GO, GO_TEXT, NOW = _FIRST["GO"], _FIRST["GO_TEXT"], YELLOW
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ------------------------------------------------------------ sample picture
def sample_scene(scale=1, missing=False):
    """A drawn circuit board with a millimetre ruler, W x H times scale (BGR).

    scale    a whole number. All positions below are for scale 1 and are multiplied by it.
             A larger picture is used for the zoom animations.
    missing  True leaves one resistor off its pads. That is the "bad part" of the compare
             and inspect animations.

    The board has a chip with pins and tracks, two chip resistors, three round pads and, at
    the bottom, a ruler with 10 pixels per millimetre at scale 1. The constant MM and the
    mouse paths in PATHS depend on these positions.
    """
    s = scale
    im = np.full((H * s, W * s, 3), (62, 96, 30), np.uint8)

    def box(x0, y0, x1, y1, col):
        """Fill the rectangle from (x0, y0) up to, but not including, (x1, y1)."""
        cv2.rectangle(im, (int(x0 * s), int(y0 * s)), (int(x1 * s) - 1, int(y1 * s) - 1), col, -1)

    def trace(*pts):
        """Draw a copper track through the given points."""
        cv2.polylines(im, [np.int32([(x * s, y * s) for x, y in pts])], False, (84, 132, 52), 3 * s, cv2.LINE_AA)
    for i in range(6):
        x = 86 + i * 12
        trace((x, 28), (x, 14 - i), (x + 14, 2 - i))
        trace((x, 84), (x, 98 + i), (x - 22, 112 + i))
    trace((42, 40), (74, 40), (86, 28))
    trace((182, 60), (166, 60), (158, 76))
    for i in range(6):                    # chip pins, then the body
        x = 86 + i * 12
        box(x - 3, 25, x + 3, 36, (205, 210, 214))
        box(x - 3, 76, x + 3, 87, (205, 210, 214))
    box(78, 34, 154, 78, (38, 36, 34))
    cv2.circle(im, (86 * s, 70 * s), 3 * s, (90, 88, 86), -1, cv2.LINE_AA)
    cv2.putText(im, "MV 356", (92 * s, 60 * s), FONT, 0.45 * s, (190, 190, 190), s, cv2.LINE_AA)
    for x, y in ((22, 32), (182, 52)):    # chip resistors
        box(x, y, x + 40, y + 18, (200, 206, 210))
        if not (missing and x == 182):
            box(x + 8, y - 1, x + 32, y + 19, (45, 42, 40))
            cv2.putText(im, "103", (int((x + 10) * s), int((y + 13) * s)), FONT, 0.32 * s, (235, 235, 235), s,
                        cv2.LINE_AA)
    for x, y in ((30, 78), (214, 24), (232, 92)):
        cv2.circle(im, (x * s, y * s), 9 * s, (120, 190, 214), -1, cv2.LINE_AA)
        cv2.circle(im, (x * s, y * s), 4 * s, (24, 30, 22), -1, cv2.LINE_AA)
    box(0, 122, W, H, (214, 220, 222))    # ruler, 10 px per mm
    for i in range(1, 26):
        x = i * 10
        box(x - 0.5, 122, x + 0.5, 133 if i % 5 == 0 else 128, (30, 30, 30))
        if i % 5 == 0:
            cv2.putText(im, str(i), (int((x - 5) * s), 143 * s), FONT, 0.32 * s, (30, 30, 30), s, cv2.LINE_AA)
    return im


# The animations that show how to draw a mark with the mouse. Demos._path() plays them.
# The points are positions on the sample board, in animation pixels: the Distance path runs
# across the chip, the Circle path from the centre of a pad to its edge, the calibrate path
# along 10 mm of the ruler.
# name -> (kind, mouse path). "drag" holds the button down; "click" clicks each corner.
PATHS = {
    "Distance": ("drag", [(78, 56), (154, 56)]),
    "Rectangle": ("drag", [(78, 34), (154, 78)]),
    "Circle": ("drag", [(30, 78), (39, 78)]),
    "Arrow": ("drag", [(200, 104), (204, 74)]),
    "Angle": ("click", [(78, 78), (78, 34), (154, 34)]),
    "Area": ("click", [(182, 52), (222, 52), (222, 70), (182, 70)]),
    "calibrate": ("drag", [(50, 127), (150, 127)]),
}


def _ease(x):
    """Return x, limited to 0..1, on a curve that starts and ends slowly. It makes a movement look natural."""
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _wave(t):
    """Return a value that goes smoothly from 0 up to 1 and back to 0 while t goes from 0 to 1.

    An animation that moves a slider uses it, so the loop has no jump at its end.
    """
    return 0.5 - 0.5 * math.cos(2 * math.pi * t)


def _label(im, text, pos="bottom"):
    """Draw a caption on a dark box into the frame im, in the centre at the bottom or the top. Changes im."""
    (w, h), _ = cv2.getTextSize(text, FONT, 0.42, 1)
    y = H - 8 if pos == "bottom" else 16
    x = (W - w) // 2
    cv2.rectangle(im, (x - 6, y - h - 5), (x + w + 6, y + 6), (24, 20, 16), -1)
    cv2.putText(im, text, (x, y), FONT, 0.42, (235, 240, 240), 1, cv2.LINE_AA)


def _cursor(im, p, down=False):
    """Draw a mouse pointer with its tip at p into the frame im. Changes im.

    down adds a ring round the tip, which stands for "the button is pressed".
    """
    x, y = int(p[0]), int(p[1])
    if down:
        cv2.circle(im, (x, y), 9, (63, 210, 255), 2, cv2.LINE_AA)
    pts = np.int32([(x, y), (x, y + 16), (x + 4, y + 12), (x + 7, y + 18), (x + 10, y + 17), (x + 7, y + 11),
                    (x + 12, y + 11)])
    cv2.fillPoly(im, [pts], (255, 255, 255), cv2.LINE_AA)
    cv2.polylines(im, [pts], True, (0, 0, 0), 1, cv2.LINE_AA)


def _view(im, scale, cx, cy):
    """Return a W x H frame that looks at the picture im, like the app window looks at the camera picture.

    scale   frame pixels per pixel of im.
    cx, cy  the point of im that comes in the centre of the frame.

    The zoom, pan, fit and actual-size animations use it. Places outside im are dark.
    """
    m = np.float32([[scale, 0, W / 2 - cx * scale], [0, scale, H / 2 - cy * scale]])
    return cv2.warpAffine(im, m, (W, H), flags=cv2.INTER_LINEAR, borderValue=(11, 9, 7))


class Demos:
    """Draws animation frames with the app's own image and measuring functions.

    The animations can run on two kinds of pictures:
    - the sample board (use_sample), with default settings, and
    - the user's own camera picture and settings (use_live), so a tip shows what a control
      does to the picture the user sees right now.
    Help._use_context() chooses between them before each animation starts.

    Attributes
        c         the "core" object with the functions and constants of microview/app.py.
        sample    the three sample pictures, kept so use_sample() can put them back.
        good      the picture most animations draw on, W x H.
        bad       the picture of the part to check in compare animations, W x H.
        big       the "good" picture at twice the size, for animations that zoom.
        noise     fixed random noise for the "Noise averaging" animation. The seed is fixed,
                  so the noise is the same in every frame and the picture does not flicker.
        live      True while the user's own picture is in use.
        adj       the adjustments an animation starts from.
        ref_live  True when "good" is the user's reference picture.
        unit, mmpp, color, cmp_mode   the unit, scale, mark colour and compare mode in use.
        px        camera pixels per animation pixel (1 for the sample board).
    """

    def __init__(self, core):
        """Draw the sample pictures once and start with the sample board. core: see the class text."""
        self.c = core
        self.good, self.bad = sample_scene(), sample_scene(missing=True)
        self.big = cv2.resize(sample_scene(4), (W * 2, H * 2), interpolation=cv2.INTER_AREA)
        self.noise = np.random.default_rng(3).normal(0, 34, self.good.shape)
        self.sample = (self.good, self.bad, self.big)
        self.use_sample()

    def use_sample(self):
        """Show the drawn example board with default settings (also used for the guide)."""
        self.good, self.bad, self.big = self.sample
        self.live, self.adj, self.ref_live = False, self.c.DEFAULT_ADJ, False
        self.unit, self.mmpp, self.px, self.color, self.cmp_mode = "mm", MM, 1.0, YELLOW, "Off"

    def use_live(self, img, adj, ref, unit, mmpp, color):
        """Show the user's own picture. img has no adjustments yet; they are applied from adj.

        img    the picture to animate (BGR, any size).
        adj    the adjustments the animations start from.
        ref    the reference picture for compare animations, or None. It is used only when
               it has the size of img.
        unit, mmpp, color   the unit, the scale (mm per camera pixel, or None) and the mark
               colour of the app, so marks in an animation show the user's real sizes.
        """
        self.use_sample()
        # An animation frame has a fixed shape (W : H). Cut the largest part of that shape
        # out of the middle of the picture: (cw, ch) is its size and (x, y) its corner. Then
        # shrink that part to the frame size. The picture is not squeezed.
        h, w = img.shape[:2]
        cw, ch = (w, round(w * H / W)) if w * H <= h * W else (round(h * W / H), h)
        x, y = (w - cw) // 2, (h - ch) // 2

        def small(im, k=1):
            """Return the middle part of im, shrunk to k times the frame size."""
            return cv2.resize(im[y:y + ch, x:x + cw], (W * k, H * k), interpolation=cv2.INTER_AREA)
        self.live, self.adj, self.unit, self.color = True, adj, unit, color
        self.good = self.bad = small(img)
        self.big = small(img, 2)
        self.px = cw / W                  # camera pixels per animation pixel
        self.mmpp = mmpp                  # per camera pixel; None when not calibrated
        if ref is not None and ref.shape == img.shape:
            self.good, self.ref_live = small(ref), True

    def _marks(self, im, marks, unit=None, mmpp=0):
        """Draw marks with their labels beside the shape, so the drawing stays visible.

        im     the frame to draw on. It is not changed.
        marks  marks like those of the app, with their points in animation pixels.
        unit   a unit to use in place of the one in use.
        mmpp   a scale to use in place of the one in use. None means "not calibrated".
               0, the default, means "not given", because None already has a meaning.

        Returns a new frame. In the app a label sits on its shape. An animation frame is
        small, and the label would hide the shape, so here the label goes above the shape,
        or below it when there is no room above.
        """
        c = self.c
        unit, mmpp = unit or self.unit, self.mmpp if mmpp == 0 else mmpp
        items = []
        # Each mark goes through primitives() twice. The shapes come from the points in
        # animation pixels. The label text comes from the same points in camera pixels
        # ("real"), so the numbers are the sizes on the user's real picture.
        for m in marks:
            real = {**m, "pts": [(a * self.px, b * self.px) for a, b in m["pts"]]}
            words = [p[2] for p in c.primitives(real, mmpp, unit) if p[0] == "text" and p[2]]
            shapes = [p for p in c.primitives(m, mmpp, unit) if p[0] != "text"]
            items.append((self.color, shapes))
            # Place the label. (tw, th) is about half the size of the text box, estimated from
            # the number of letters and lines. top and low are the upper and lower edge of the
            # shape (a circle reaches its radius r beyond its two points). cx keeps the box
            # inside the frame. A mark without shapes (a Note) keeps its text at its point.
            if words:
                r = math.dist(*m["pts"]) if m["type"] == "Circle" else 0
                xs, ys = [a for a, _ in m["pts"]], [b for _, b in m["pts"]]
                lines = words[0].split("\n")
                tw, th = 4 * max(map(len, lines)) + 6, 9 * len(lines) + 3
                top, low = min(ys) - r, max(ys) + r
                cx = min(max((min(xs) + max(xs)) / 2, tw), W - tw)
                cy = top - th - 6 if top - 2 * th - 6 > 0 else low + th + 6
                items.append((self.color, [("text", (cx, cy) if shapes else m["pts"][0], words[0])]))
        return c.burn(im, c.render_overlay((W, H), items))

    def _path(self, name, t):
        """Return the frame at time t of an animation that draws a mark with the mouse. name is a key of PATHS.

        Until t = 0.62 the pointer moves along the path and the mark grows with it. After
        that the finished mark stays in view until the loop starts again.
        """
        # seg is the position on the path, counted in segments: 1.5 is half way along the
        # second segment. i is the segment and k the eased position inside it. The factor
        # 1.25 lets the pointer reach each corner a little early and wait there, like a hand does.
        # cur is the pointer position.
        kind, path = PATHS[name]
        seg = min(t / 0.62, 1) * (len(path) - 1)
        i = min(int(seg), len(path) - 2)
        k = _ease((seg - i) * 1.25)
        cur = tuple(a + (b - a) * k for a, b in zip(path[i], path[i + 1]))
        done = t >= 0.62
        im = self.good.copy()
        # A drag shows the mark from the start point to the pointer. A click path shows the
        # corners reached so far plus the pointer. A calibration is drawn as a Distance. It
        # shows pixels during the drag and millimetres once the length is "typed".
        kindname = "Distance" if name == "calibrate" else name
        pts = [path[0], cur] if kind == "drag" else path[:i + 1] + [cur]
        mark = {"type": kindname, "pts": list(path) if done else pts, "text": "Part here" if done else ""}
        if name == "calibrate":
            im = self._marks(im, [mark], mmpp=None if not done else MM, unit="mm")
            if done:
                _label(im, "Type the real length: 10", "top")
        else:
            im = self._marks(im, [mark])
        at_corner = kind == "click" and (k < 0.05 or k > 0.95)
        _cursor(im, path[-1] if done else cur, (kind == "drag" and not done) or (at_corner and t < 0.8))
        if not done:
            _label(im, "Hold the button and drag" if kind == "drag" else "Click each corner", "bottom" if
                   name != "calibrate" else "top")
        elif name == "Area":
            _label(im, "Double-click to finish")
        return im

    def frame(self, name, t):
        """Animation `name` at time t (0..1) as a W x H BGR picture.

        name  the animation: the third value of an entry in TIPS, or the last value of a
              step in TOUR. Raises KeyError for a name that is not known.
        t     the time inside one loop.

        The function is one long list of cases, one for each animation or group of like
        animations. Each case builds its frame and returns it. The cases use the real
        functions of the app through self.c wherever they can.
        Call use_sample() or use_live() first to choose the picture.
        """
        # c: the app's functions.  g: the picture to draw on.  wv: 0 -> 1 -> 0 over the loop.
        # base: the adjustments to start from.
        c, g, wv = self.c, self.good, _wave(t)
        base = self.adj
        if name in PATHS:
            return self._path(name, t)
        # ---- the sliders of the Image tab: move one adjustment up and down over its range.
        # The Sharpen animation starts from a blurred sample board, so there is something to sharpen.
        ranges = {"brightness": (-0.35, 0.35), "contrast": (0.4, 2.2), "gamma": (0.4, 2.4), "saturation": (0, 2.6),
                  "sharpen": (0, 3), "clahe": (0, 6)}
        if name in ranges:
            lo, hi = ranges[name]
            v = lo + (hi - lo) * wv
            src = cv2.GaussianBlur(g, (0, 0), 1.2) if name == "sharpen" and not self.live else g
            im = c.adjust(src, {**base, name: v}).copy()    # adjust may return its input
            _label(im, f"{v:.2f}   (yours: {self.adj[name]:.2f})" if self.live else f"{v:.2f}")
            return im
        # ---- noise averaging: the same noise, from strong to almost gone
        if name == "denoise":
            im = np.clip(g + self.noise * (1 - 0.92 * wv), 0, 255).astype(np.uint8)
            im = c.adjust(im, base).copy()
            _label(im, "Less noise" if wv > 0.5 else "Noisy")
            return im
        # ---- white balance. On the user's picture: before and after "Auto". On the sample
        # board: give the board a yellow tint first, then correct it from a spot on the white
        # ruler. For "Pick white" a pointer moves to that spot and clicks.
        if name == "autowhite" and self.live:
            fixed = t > 0.5
            im = c.adjust(g, {**base, "wb": c.white_balance(g)} if fixed else base).copy()
            _label(im, "After Auto" if fixed else "Now")
            return im
        if name in ("white", "autowhite"):
            tint = cv2.convertScaleAbs(g * np.array([0.62, 0.9, 1.1]))
            fixed = t > 0.55
            im = c.adjust(tint, {**base, "wb": c.white_balance(tint, (200, 138))}) if fixed else tint
            if name == "white":
                k = _ease(t / 0.5)
                _cursor(im, (120 + 80 * k, 60 + 78 * k), 0.5 < t < 0.65)
            _label(im, "Whites look white" if fixed else "Yellow tint", "top")
            return im
        # ---- view styles: show each mode in turn
        if name == "modes":
            mode = c.MODES[int(t * len(c.MODES)) % len(c.MODES)]
            im = c.adjust(g, {**base, "mode": mode}).copy()
            _label(im, mode + ("  (yours)" if self.live and mode == self.adj["mode"] else ""))
            return im
        # ---- focus peaking and the focus meter: blur the picture, bring it into focus, blur
        # it again. sharp goes 0 -> 1 -> 0. The meter is drawn here in the colours of the app.
        if name in ("peaking", "focus"):
            sharp = 1 - abs(2 * t - 1)
            im = cv2.GaussianBlur(g, (0, 0), 0.05 + 4 * (1 - sharp)) if sharp < 0.95 else g.copy()
            if name == "peaking":
                im = c.adjust(im, {**base, "peaking": True, "peak_level": 90.0})
                _label(im, "In focus" if sharp > 0.8 else "Turn the focus wheel")
            else:
                cv2.rectangle(im, (40, 8), (220, 24), (20, 17, 13), -1)
                col = (161, 194, 53) if sharp > 0.85 else (65, 164, 217) if sharp > 0.5 else (62, 54, 179)
                cv2.rectangle(im, (42, 10), (42 + int(176 * max(0.06, sharp)), 22), col, -1)
                _label(im, "Longest bar = sharpest" if sharp > 0.85 else "Turn the focus wheel")
            return im
        # ---- the view: zoom, pan, fit and actual size. These look at the picture of twice
        # the size (self.big), so a zoomed frame stays sharp. That is why the scales are
        # halved and the centre points doubled.
        if name == "zoom":
            z = 1 + 1.6 * wv
            im = _view(self.big, z / 2, 2 * (130 - 14 * wv), 2 * (73 - 15 * wv))
            _cursor(im, (118, 60))
            _label(im, "Turn the mouse wheel")
            return im
        if name == "Pan":
            d = 34 * math.sin(2 * math.pi * t)
            im = _view(self.big, 0.95, 2 * (126 - d / 1.9), 118)
            _cursor(im, (130 + d, 70), True)
            _label(im, "Drag to move around")
            return im
        if name == "fit":
            im = _view(self.big, *((0.95, 236, 116) if t < 0.5 else (0.5, W, H)))
            _label(im, "Zoomed in" if t < 0.5 else "Whole picture")
            return im
        if name == "actual":
            im = _view(self.big, *((0.36, W, H) if t < 0.5 else (1, 230, 116)))
            _label(im, "Fitted" if t < 0.5 else "1 camera pixel = 1 screen pixel")
            return im
        # ---- rotate, mirror, flip: "before", then "after". A rotated picture is upright, so
        # it is shrunk to the frame height and put in the middle of a dark frame.
        if name in ("Rotate", "Mirror", "Flip"):
            if t < 0.45:
                im = g.copy()
            elif name == "Rotate":
                r = cv2.resize(c.orient(g, 1, False), (H * H // W, H), interpolation=cv2.INTER_AREA)
                im = np.full_like(g, 14)
                x = (W - r.shape[1]) // 2
                im[:, x:x + r.shape[1]] = r
            else:
                im = cv2.flip(g, 1 if name == "Mirror" else 0)
            _label(im, "Before" if t < 0.45 else name)
            return im
        # ---- guides: the picture without the guide, then with it. The scale for guides() is
        # per animation pixel: the scale per camera pixel times the camera pixels per
        # animation pixel. It stays None when the user's picture is not calibrated.
        if name in ("bar", "cross", "grid"):
            im = g.copy()
            if name == "bar" and not self.live:   # hide the ruler so the scale bar is easy to see
                im[118:] = (62, 96, 30)
            if t > 0.35:
                it = c.guides((0, 0, W, H), (W, H), self.mmpp and self.mmpp * self.px, self.unit, {name: True})
                im = c.burn(im, c.render_overlay((W, H), [(c.GUIDE_COLOUR, it)]))
            return im
        # ---- note: the pointer moves to a spot and clicks, then the text appears letter by letter
        if name == "Note":
            im = g.copy()
            k = _ease(t / 0.35)
            if t > 0.45:
                word = "Check this joint"
                im = self._marks(im, [{"type": "Note", "pts": [(150, 102)], "text":
                                       word[:max(1, int((t - 0.45) / 0.3 * len(word)))]}])
            _cursor(im, (60 + 90 * k, 60 + 42 * k), 0.35 < t < 0.5)
            return im
        # ---- undo, clear, copy and mark colours: two marks, and what the button does to them.
        # The colour animation changes self.color for one frame only and then puts it back.
        if name in ("undo", "clear", "copy", "colours"):
            marks = [{"type": "Distance", "pts": [(78, 56), (154, 56)]},
                     {"type": "Rectangle", "pts": [(178, 48), (226, 74)]}]
            if name == "colours":
                self.color, old = themes.MARKS[int(t * 5) % 5], self.color
                im = self._marks(g, marks[:1])
                self.color = old
                return im
            if t > 0.5 and name != "copy":
                marks = marks[:1] if name == "undo" else []
            im = self._marks(g, marks).copy()
            if name == "copy" and t > 0.45:
                _label(im, "Copied: paste into a spreadsheet")
            return im
        # ---- units: one distance, shown in each unit in turn
        if name == "units":
            u = list(c.UNITS)[int(t * 4) % 4]
            return self._marks(g, [{"type": "Distance", "pts": [(78, 56), (154, 56)]}], unit=u)
        # ---- snapshot and snapshot timer. "at" is the time of the shot. Before it, the timer
        # counts 3, 2, 1. At the shot the frame flashes white. After it, the picture shrinks
        # into the bottom left corner, like a new picture that goes into the gallery.
        if name in ("snap", "timer"):
            im = g.copy()
            at = 0.3 if name == "snap" else 0.66
            if name == "timer" and t < at:
                cv2.putText(im, str(3 - int(t / at * 3)), (112, 92), FONT, 2, (255, 255, 255), 5, cv2.LINE_AA)
            elif at <= t < at + 0.07:
                im[:] = 255
            elif t >= at:
                k = _ease((t - at - 0.07) / 0.18)
                w = int(W - (W - 84) * k)
                h = w * H // W
                th = cv2.resize(g, (w, h), interpolation=cv2.INTER_AREA)
                im = cv2.convertScaleAbs(g, alpha=0.35)
                y = int((H - h - 6) * k)
                im[y:y + h, int(8 * k):int(8 * k) + w] = th
                if k == 1:
                    _label(im, "Saved", "top")
            return im
        # ---- record and freeze: the view moves from side to side like a live picture. Record
        # adds a red dot that blinks and a running time. Freeze stops the movement at half time.
        if name in ("record", "freeze"):
            moving = name == "record" or t < 0.5
            im = _view(self.big, 0.62, 2 * (130 + 18 * math.sin(2 * math.pi * (t if moving else 0.5))), H)
            if name == "record":
                if int(t * 6) % 2 == 0:
                    cv2.circle(im, (18, 16), 7, (60, 50, 230), -1, cv2.LINE_AA)
                cv2.putText(im, f"0:{int(t * 9):02d}", (32, 21), FONT, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
            else:
                _label(im, "Live" if moving else "Frozen: measure without shake")
            return im
        # ---- time-lapse: up to eight small pictures appear one by one. A dot moves a step in
        # each, to show that time passes between them.
        if name == "lapse":
            n = int(t * 8)
            im = cv2.convertScaleAbs(g, alpha=0.4)
            for i in range(min(n + 1, 8)):
                x, y = 10 + (i % 4) * 62, 18 + (i // 4) * 50
                th = cv2.resize(g, (54, 30), interpolation=cv2.INTER_AREA)
                cv2.circle(th, (8 + i * 5, 15), 4, YELLOW_BGR, -1)
                im[y:y + 30, x:x + 54] = th
            _label(im, "One picture every few seconds")
            return im
        # ---- focus stack: first only the left side is sharp, then only the right side, then
        # the merged result. ramp goes from 0 at the left edge to 1 at the right edge and
        # mixes the sharp picture with a blurred copy.
        if name == "stack":
            ramp = np.linspace(0, 1, W, dtype=np.float32)[None, :, None]
            bl = cv2.GaussianBlur(g, (0, 0), 3.5)
            if t < 0.66:
                a = ramp if t < 0.33 else 1 - ramp
                im = np.clip(g * (1 - a) + bl * a, 0, 255).astype(np.uint8)
                _label(im, "Left side sharp" if t < 0.33 else "Right side sharp")
            else:
                im = g.copy()
                _label(im, "Merged: sharp everywhere")
            return im
        # ---- compare: "good" is the reference and "bad" is the part to check. The compare
        # animation shows the four modes in turn, a quarter of the loop each. In Split mode
        # the split line moves.
        if name in ("compare", "blink", "reference"):
            if name == "reference":
                im = (g if t < 0.5 else self.bad).copy()
                _label(im, "1. Known good part = reference" if t < 0.5 else "2. Swap in the part to check")
                return im
            mode = c.COMPARE[1:][min(4, int(t * 5))] if name == "compare" else "Split"
            if mode == "Blink":
                im = (g if int(t * 24) % 2 else self.bad).copy()
            else:
                im = c.compare(self.bad, g, mode, 0.25 + 0.6 * ((t * 4) % 1) if mode == "Split" else 0.5).copy()
            _label(im, mode)
            return im
        # ---- the compare slider: move the amount up and down, in the user's own compare mode
        # when the user has a reference and that mode has an amount.
        if name == "cmp_pos":
            mode = self.cmp_mode if self.ref_live and self.cmp_mode in ("Blend", "Difference") else "Split"
            im = c.compare(self.bad, g, mode, 0.1 + 0.85 * wv).copy()
            _label(im, "Reference | this part" if mode == "Split" else mode)
            return im
        # ---- inspection: the result stamps PASS, FAIL and CHECK in turn, or a small picture
        # of the report page with three cards that appear one after the other.
        if name in ("pass", "report"):
            words = [("PASS", (105, 127, 29)), ("FAIL", (62, 54, 179)), ("CHECK", (40, 130, 190))]
            if name == "report":
                im = np.full_like(g, 244)
                for i in range(3):
                    x = 10 + i * 82
                    if t > i * 0.2:
                        im[34:78, x:x + 76] = cv2.resize(self.bad if i == 1 else g, (76, 44))
                        cv2.putText(im, words[i][0], (x, 94), FONT, 0.42, words[i][1], 1, cv2.LINE_AA)
                        cv2.line(im, (x, 104), (x + 60, 104), (190, 185, 180), 2)
                cv2.putText(im, "Inspection report", (10, 22), FONT, 0.5, (40, 35, 27), 1, cv2.LINE_AA)
                return im
            word, col = words[int(t * 3) % 3]
            im = (self.bad if word == "FAIL" else g).copy()
            cv2.rectangle(im, (78, 4), (182, 30), col, -1)
            cv2.putText(im, word, (130 - 6 * len(word), 24), FONT, 0.65, (255, 255, 255), 2, cv2.LINE_AA)
            return im
        # ---- histogram: the brightness goes up and down, and the histogram of the green
        # channel is drawn over the lower part. The height is scaled to the fourth highest
        # bar, so a few very high bars do not flatten the rest.
        if name == "hist":
            im = c.adjust(g, {**base, "brightness": -0.35 + 0.7 * wv}).copy()
            h = cv2.calcHist([im], [1], None, [64], [0, 256]).ravel()
            h = np.minimum(1, h / (np.sort(h)[-4] + 1))
            cv2.rectangle(im, (0, 92), (W, H), (20, 17, 13), -1)
            cv2.polylines(im, [np.int32([(i * W / 63, H - 3 - 46 * v) for i, v in enumerate(h)])], False,
                          (109, 201, 73), 1, cv2.LINE_AA)
            _label(im, "Too dark" if wv < 0.25 else "Too bright" if wv > 0.75 else "Good", "top")
            return im
        raise KeyError(name)


YELLOW_BGR = (63, 210, 255)               # the colour YELLOW in the blue, green, red order of OpenCV

# ------------------------------------------------------------ tooltip texts
# The key is the name the app gives a control in Help.tip(). For a button or a check box that
# is the text on it. Other controls have a short name of their own, such as "focus_meter".
# The same key finds the control for the tour (TOUR) and its section in the guide (anchor()).
# A control whose key is not in this table gets no tip.
# The animation is a name that Demos.frame() knows.
# control -> (title, explanation, animation or None)
TIPS = {
    "Project": ("Project", "Keeps a job together in one file: settings, calibrations, pictures and videos. "
                "Create, open, save or close a project here. Project log shows who did what. File locations shows "
                "where the app keeps its files. "
                "Theme changes the colours of the app.", None),
    "project_badge": ("Open project", "Green when a project is open. Click to see and manage its files.", None),
    "Snapshot": ("Snapshot  (S)", "Saves the picture you see now. Marks and the scale bar are included unless you turn "
                 "that off in the Capture tab.", "snap"),
    "Record": ("Record video  (V)", "Starts a video. Click again to stop and save it. Zoom in the app doesn't affect "
               "the video.", "record"),
    "Freeze": ("Freeze  (Space)", "Holds the picture still so you can measure without shake. Click again to go live.",
               "freeze"),
    "Open…": ("Open a picture  (Ctrl+O)", "Opens a saved picture so you can measure it or add notes. Snapshots taken "
              "while calibrated remember their scale.", None),
    "Fit": ("Fit to window  (F)", "Shows the whole picture.", "fit"),
    "1:1": ("Actual size  (1)", "Shows every camera pixel at full size, best for judging sharpness.", "actual"),
    "Rotate": ("Rotate  (R)", "Turns the picture a quarter turn. Your marks turn with it.", "Rotate"),
    "Mirror": ("Mirror  (H)", "Swaps left and right.", "Mirror"),
    "Flip": ("Flip", "Turns the picture upside down as a mirror image.", "Flip"),
    "Full screen": ("Full screen  (F11)", "Fills the screen with the picture. Press Esc to come back.", None),
    "Help": ("Help  (F1)", "Opens the guide, the tours and the shortcut list. F1 jumps straight to help for "
             "whatever the mouse is over.", None),
    "Tour": ("Tour", "Shows every feature step by step. Run it again whenever you like.", "Distance"),
    "Picture tips": ("Picture tips", "Turns these pop-up tips on or off.", None),
    "update": ("Check version", "Asks GitHub if a newer Micro View is there. When one is, the button turns green and "
               "shows its number. Click it to update this copy of the app in its own folder. Your settings, "
               "pictures and projects stay as they are.", None),
    "focus_meter": ("Focus meter", "Turn the focus wheel until the bar is as long as it gets. Click the bar to start "
                    "over with a new part.", "focus"),
    "fps": ("Frame rate (FPS)", "How many pictures the camera really gives in one second. A dark picture or a high "
            "resolution can make it lower. It shows -- when no camera is connected.", None),
    "gallery": ("Recent pictures", "Click a picture to open it and measure on it. Right-click to find the file in its "
                "folder.", None),

    "brightness": ("Brightness", "Makes everything lighter or darker. Double-click any slider to reset it.",
                   "brightness"),
    "contrast": ("Contrast", "Widens the gap between light and dark, so edges stand out.", "contrast"),
    "gamma": ("Gamma", "Brings out detail in dark areas without washing out the bright ones.", "gamma"),
    "saturation": ("Colour", "0 is grey, 1 is normal, higher is more vivid.", "saturation"),
    "sharpen": ("Sharpen", "Crisps up edges. It can't rescue a picture that is out of focus.", "sharpen"),
    "clahe": ("Local contrast", "Evens out the light and lifts faint detail, such as laser-etched chip markings.",
              "clahe"),
    "denoise": ("Noise averaging", "Blends several frames for a cleaner picture. Moving parts will smear, so keep "
                "things still.", "denoise"),
    "Auto": ("Auto white balance", "Balances colours over the whole picture. Works best when no single colour fills "
             "the view.", "autowhite"),
    "Pick white…": ("Pick white", "Click this, then click something in the picture that should be white or grey.",
                    "white"),
    "Reset": ("Reset white balance", "Goes back to the camera's own colours.", None),
    "view_mode": ("View style", "Different ways to look at the same part. Negative and Edges can make faint markings "
                  "and cracks easier to see.", "modes"),
    "Focus peaking (sharp edges in red)": ("Focus peaking  (K)", "Paints whatever is in focus red while you turn the "
                                           "focus wheel.", "peaking"),
    "peak_level": ("Peaking threshold", "Lower marks more edges, higher marks only the sharpest.", "peaking"),
    "Also adjust opened pictures": ("Also adjust opened pictures", "Saved pictures already include the adjustments "
                                    "they were taken with. Turn this on to adjust them again.", None),
    "Reset all adjustments": ("Reset all adjustments", "Sets everything on this tab back to normal.", None),
    "histogram": ("Histogram", "Shows dark tones on the left and bright ones on the right. Piled up against an edge "
                  "means detail is being lost.", "hist"),

    "Pan": ("Move the picture  (P)", "Drag to move around when zoomed in. With any other tool, drag with the right "
            "button instead.", "Pan"),
    "Distance": ("Distance  (D)", "Hold the button on one edge, drag to the other, let go. Hold Shift to keep the line "
                 "straight.", "Distance"),
    "Rectangle": ("Rectangle", "Drag from corner to corner. Shows width, height and area.", "Rectangle"),
    "Circle": ("Circle", "Start at the centre and drag out to the edge. Shows diameter and area.", "Circle"),
    "Angle": ("Angle", "Click three points: one end, the corner, the other end.", "Angle"),
    "Area": ("Area", "Click around any shape, then double-click or press Enter to finish. Shows area and perimeter.",
             "Area"),
    "Arrow": ("Arrow", "Drag towards the thing you're pointing at, then type a label if you want one.", "Arrow"),
    "Note": ("Note", "Click a spot and type your text.", "Note"),
    "Undo": ("Undo  (Ctrl+Z)", "Removes the last mark.", "undo"),
    "Clear marks": ("Clear marks  (Delete)", "Removes all marks from this picture. This can't be undone.", "clear"),
    "Copy values": ("Copy values", "Copies all measurements, ready to paste into a spreadsheet.", "copy"),
    "colours": ("Mark colour", "The colour for the next mark you draw.", "colours"),
    "cal_list": ("Saved calibrations", "Choose the one that matches your current focus and stand height. The app uses "
                 "it only with the microscope and the resolution it was made with.", None),
    "Calibrate…": ("Calibrate", "Click this, drag along a ruler, then type the real length. Do it again whenever the "
                   "focus or stand height changes.", "calibrate"),
    "Remove": ("Remove calibration", "Deletes the calibration selected above.", None),
    "Use with this microscope": ("Use with this microscope", "Connects a calibration from an older version to the "
                                 "microscope in use. Do this only if you made it with this microscope.", None),
    "Print calibration grid…": ("Print calibration grid", "Prints a page of 1 cm or 1 inch squares with fine ticks, "
                                "to calibrate with when you have no ruler. Print it at 100% and check it with a "
                                "ruler.", None),
    "units": ("Units", "Switch at any time. Existing measurements convert by themselves.", "units"),
    "Scale bar (needs calibration)": ("Scale bar", "Shows real size on screen and in saved pictures.", "bar"),
    "Crosshair": ("Crosshair  (C)", "Marks the exact centre, handy for lining parts up.", "cross"),
    "Grid": ("Grid  (G)", "Evenly spaced lines. In real units once you've calibrated.", "grid"),

    "device": ("Camera", "Auto finds the microscope that you used last, and the model that Micro View knows (USB ID "
               "349C:3601). If it finds neither, it asks you to choose a camera. It never opens a webcam "
               "that you did not choose.", None),
    "Name camera…": ("Name camera", "Gives the connected camera a name that you know, for example Round microscope. "
                    "The camera list and the messages then show this name. An empty name brings back the USB "
                    "name.", None),
    "resolution": ("Resolution", "Shows all the picture sizes that the connected camera has, the largest first. A "
                   "larger size shows more detail, but it can be slower. Each calibration only works at the "
                   "resolution it was made in.", None),
    "Camera controls…": ("Camera controls", "Opens the controls inside the camera: exposure, gain, white balance and "
                        "focus. You see only the ones that your camera has and that change its picture. They "
                        "change the picture before it is captured, so they can bring back detail in areas that are "
                        "too bright or too dark.", None),
    "control_exposure": ("Exposure", "How long the camera collects light for each picture. Lower brings back "
                         "detail in bright areas. Higher shows more in dark areas, but the frame rate can drop.", None),
    "control_gain": ("Gain", "Makes a dark picture brighter inside the camera. It also adds noise, so first try more "
                     "light or a higher exposure.", None),
    "control_white": ("White balance", "The colour of your light. Set it so that white parts look white.", None),
    "control_focus": ("Focus", "Moves the lens of a camera that has a focus motor. A new focus changes the size of "
                      "things in the picture, so calibrate again.", None),
    "Camera defaults": ("Camera defaults", "Sets the controls back to the values of the camera maker.", None),
    "PNG (best quality)": ("PNG", "Keeps every detail. Best for measuring later.", None),
    "JPG (smaller)": ("JPG", "Smaller files with a tiny loss of detail.", None),
    "Include marks and scale bar": ("Include marks", "Draws your measurements and scale bar into saved pictures and "
                                    "videos.", "bar"),
    "Also save a copy without marks": ("Clean copy", "Saves a second, unmarked picture with _clean in its name.",
                                       None),
    "Snapshot in 3 s (no shake)": ("Snapshot timer", "Gives you three seconds to let go, so the picture isn't "
                                   "shaken.", "timer"),
    "watch_limit": ("Change for a snapshot", "How much of the picture must change, in percent, from 0.5 to 99. While "
                    "the app watches, the button shows the change now. So you can see which number fits.", None),
    "Start watching": ("Snapshot at a change", "Takes a snapshot by itself when enough of the picture changes, for "
                       "example when you put a new part below the lens. It waits until the picture is still. The "
                       "empty view from the start is not saved again. Click again to stop.", None),
    "Open folder": ("Open folder", "Shows your saved pictures and videos.", None),
    "Change folder…": ("Change folder", "Choose where pictures and videos are saved.", None),
    "lapse_every": ("Seconds between pictures", "0.5 or more.", None),
    "lapse_count": ("Number of pictures", "The time-lapse stops by itself after this many.", None),
    "Start time-lapse": ("Time-lapse", "Takes a picture every few seconds, then joins them into a video. Good for "
                         "slow changes such as corrosion or drying.", "lapse"),
    "Start focus stack": ("Focus stack", "Start, turn the focus slowly from the bottom of the part to the top, then "
                          "finish. Keep the part still.", "stack"),
    "Show height map": ("Height map", "After a focus stack: shows which areas of the part are high (red) and which "
                        "are low (blue).", None),
    "Start stitching": ("Stitching", "For a part larger than the view. Start, slide the part slowly below the lens, "
                        "then finish. The hint above the picture tells you what to do: move on, slow down, wait for "
                        "the focus, or move back. A piece goes in only when it is sharp and fits surely. At the "
                        "finish the app fits all pieces together, which takes some seconds.", None),

    "Snap to edges": ("Snap to edges", "The ends of a Distance jump to the nearest sharp edge along the line. Two "
                      "people then get the same result.", None),
    "nominal": ("Nominal size", "The size the part must have, in the unit you chose. Each new Distance then shows OK "
                "in green or OUT in red. Leave it empty for no check.", None),
    "tolerance": ("Tolerance", "How far the size can be from the nominal size, plus or minus.", None),
    "Count objects": ("Count objects", "Finds the separate objects in the picture, such as particles or holes, and "
                      "outlines each one with its area. Copy values gives the list.", None),
    "Save marks…": ("Save marks", "Saves the marks of this picture in a file, to use them again on the next "
                    "part.", None),
    "Load marks…": ("Load marks", "Puts saved marks on this picture. Each mark measures this part again.", None),
    "Correct lens from grid": ("Lens correction", "A cheap lens bends straight lines near the edge. Show the printed "
                               "calibration grid, in focus, and click. The app then straightens the picture.", None),
    "Lens correction off": ("Lens correction off", "Shows the picture as the camera gives it.", None),
    "Read code from picture": ("Read code", "Reads a QR code or a barcode in the picture and puts its text in the Part "
                               "box.", None),
    "Report as PDF": ("PDF report", "Makes the report as a PDF file with six parts on a page, and opens it.", None),
    "alarm": ("Difference alarm", "With a reference set, the app measures how much of the picture differs from it. "
              "Above this limit the value turns red, and the result log gets a note. For a small part, use an "
              "area.", None),
    "part": ("Part name", "A name or serial number. It goes into the log and the file name.", None),
    "search_engine": ("Search engine", "The web page that Search the web opens. The app remembers your choice.", None),
    "Search the web": ("Search the web", "Find out what you see. The app copies the picture without marks and opens "
                       "the search page in your browser. Paste the picture there with Ctrl+V (Cmd+V on macOS). The app "
                       "sends nothing: the picture goes to the search engine only when you paste it.", None),
    "notes": ("Notes", "What you saw. Saved with the next result.", None),
    "PASS": ("PASS", "Logs a good part and saves its picture.", "pass"),
    "FAIL": ("FAIL", "Logs a bad part and saves its picture.", "pass"),
    "CHECK": ("CHECK", "Logs a part you want to look at again.", "pass"),
    "Create and open report": ("Report", "Makes a page with every logged part, its picture and result. You can print "
                               "it from the browser.", "report"),

    "Use current view": ("Set the reference", "Put a known good part under the lens and click this. Then swap in the "
                         "part you want to check.", "reference"),
    "Load…": ("Load a reference", "Uses a saved picture of a good part.", None),
    "Line up with the reference": ("Line up with the reference",
        "Moves and turns the picture until it fits the reference, so a part that is not in exactly "
        "the same position gives no false alarm. The zoom must be the same.", None),
    "Save reference…": ("Save the reference",
        "Saves the reference picture with its areas in one file. Load… brings both back.", None),
    "areas": ("Areas to check",
        "Each area has its own limit. A small missing part is a large share of its own area, so the "
        "app can find it. Double-click an area to change it.", None),
    "Add area…": ("Add an area",
        "Shows the reference. Drag a box around one part, then type a name and a limit.", None),
    "Change area…": ("Change an area",
        "Changes the name and the limit of the area that is selected in the list.", None),
    "Remove area": ("Remove an area",
        "Removes the area that is selected in the list.", None),
    "Clear": ("Clear the reference", "Switches comparing off.", None),
    "compare_mode": ("Compare style", "Line the parts up in Split or Blend first. Highlight marks what differs "
                     "in red. Difference and Blink make changes jump out.", "compare"),
    "compare_pos": ("Compare amount", "Moves the split line, or sets how strong the blend or difference is.",
                    "cmp_pos"),
}

# The steps of the guided tour, in the order shown.
# The tab number is the position of the tab in the side panel (0 Image, 1 Measure, 2 Capture,
# 3 Inspect, 4 Compare). The tour opens that tab before it points at the control. None is for
# a control outside the tabs. The control is a key of TIPS, or "canvas" for the picture itself.
# "Tour of the ... tab" in the Help menu plays only the steps with that tab number.
# (tab number or None, control to point at, title, text, animation)
TOUR = [
    (None, "canvas", "Welcome to Micro View", "This tour shows you everything the app can do. Use Next or the arrow "
     "keys, or press Esc to stop. You can keep using the app while it runs.", "Distance"),
    (None, "canvas", "The live picture", "This is what the microscope sees. Turn the mouse wheel to zoom in on a spot, "
     "and drag with the right button to move around. Try it now.", "zoom"),
    (None, "focus_meter", "Get it sharp", "Turn the focus wheel on the microscope and watch this bar. When it stops "
     "getting longer, you're in focus.", "focus"),
    (None, "Freeze", "Freeze", "Press Space to hold the picture still, and Space again to go live. Freezing first "
     "makes measuring much easier.", "freeze"),
    (None, "Snapshot", "Take a picture", "Press S to save what you see, with your measurements on it.", "snap"),
    (None, "gallery", "Your pictures", "Snapshots appear along the bottom. Click one to open it, and press L to return "
     "to the live view.", None),
    (None, "Record", "Record video", "Press V to start and again to stop.", "record"),
    (None, "Rotate", "Turn the picture", "Rotate, Mirror and Flip help when the part is the wrong way round.",
     "Rotate"),
    (0, "brightness", "Improve the picture", "These sliders change brightness, contrast and colour as you watch. "
     "Double-click a slider to reset it.", "contrast"),
    (0, "Pick white…", "Fix the colours", "If whites look tinted, click Pick white, then click something white in the "
     "picture.", "white"),
    (0, "view_mode", "Other ways to look", "Try Negative, False colour or Edges to bring out faint markings and "
     "cracks.", "modes"),
    (0, "Focus peaking (sharp edges in red)", "Focus peaking", "Paints the sharp parts red, so you can see exactly "
     "what is in focus.", "peaking"),
    (1, "Calibrate…", "Calibrate first", "To get real sizes, put a ruler under the lens. Click Calibrate, drag along a "
     "known length and type it in. Repeat this whenever the focus or stand height changes.", "calibrate"),
    (1, "Print calibration grid…", "No ruler? Print a grid", "Click here to print a page of 1 cm or 1 inch squares "
     "with fine ticks. Print it at 100% and check it with a ruler. Then calibrate on it as you would on a "
     "ruler.", None),
    (1, "Distance", "Measure a distance", "Pick Distance, hold the button on one edge and drag to the other. Hold "
     "Shift for a straight line.", "Distance"),
    (1, "Circle", "Circles and boxes", "For a circle, start in the centre and drag to the edge. For a rectangle, drag "
     "corner to corner.", "Circle"),
    (1, "Angle", "Angles", "Click three points: one end, the corner, the other end.", "Angle"),
    (1, "Area", "Any shape", "Click around the outline and double-click to finish.", "Area"),
    (1, "Note", "Arrows and notes", "Point things out and add text. Undo removes the last mark.", "Arrow"),
    (1, "Scale bar (needs calibration)", "Guides", "Show a scale bar, crosshair or grid over the picture.", "bar"),
    (2, "Snapshot in 3 s (no shake)", "Saving pictures", "Choose the file type and folder here. The timer gives the "
     "stand a moment to stop shaking.", "timer"),
    (2, "Start watching", "Snapshot at a change", "The app watches the picture. Put a new part below the lens, and it "
     "takes a snapshot by itself.", None),
    (2, "Start time-lapse", "Time-lapse", "Set how often and how many, then start. You get the pictures and a video.",
     "lapse"),
    (2, "Start focus stack", "Tall parts", "Start, slowly turn the focus from bottom to top, then finish. You get one "
     "picture that is sharp all over.", "stack"),
    (2, "Start stitching", "Large parts", "Start, slowly slide the part below the lens, then finish. You get one "
     "large picture that you can measure.", None),
    (3, "part", "Inspect parts", "Type a part name and any notes.", None),
    (3, "PASS", "Pass or fail", "One click saves the picture and logs the result.", "pass"),
    (3, "Create and open report", "Report", "Turns the log into a page you can print or share.", "report"),
    (4, "Use current view", "Compare with a good part", "Put a known good part under the lens and click Use current "
     "view. Then swap in the part you want to check.", "reference"),
    (4, "compare_mode", "Spot the difference", "Split and Blend help you line the parts up. Difference and Blink show "
     "what changed.", "compare"),
    (None, "Project", "Keep a job in a project", "A project is one file with your settings, calibrations, "
     "pictures and videos. Click Project to create or open one. The project you had open comes back when you start "
     "the app, and the green badge at the top right shows its name. Project log in the same menu shows who did "
     "what.", None),
    (None, "Picture tips", "Picture tips", "Rest the mouse on any control for a tip like this, shown on your own live "
     "picture. Untick this box if you'd rather not see them.", "brightness"),
    (None, "Help", "Help when you need it", "Press F1 at any time. The guide opens at whatever the mouse is over or "
     "the tool you're using.", None),
    (None, "Tour", "That's everything", "Click here to run this tour again.", None),
]


# Animations that need the example board to make sense (a ruler, a tint, a missing part, two focus heights)
ON_SAMPLE = {"calibrate", "white", "stack", "reference", "report", "pass"}
# Animations that start from the picture before adjustments, and apply the user's settings themselves
RAW = {"brightness", "contrast", "gamma", "saturation", "sharpen", "clahe", "denoise", "autowhite", "modes", "peaking",
       "hist"}


# ------------------------------------------------------------ user interface
class Help:
    """The help of the app: tooltips with moving pictures, the guided tour, the Help menu and F1.

    The app makes one Help object before it builds its window, and then calls tip() for each
    control it creates. All methods run on the UI thread.

    Attributes
        app, root  the App object and its Tk root window.
        demos      the Demos object that draws the animation frames.
        zoom       the scale of the screen (1.0 at 96 dots per inch). Animations are
                   enlarged by it, so they do not look tiny on a high-resolution screen.
        targets    key -> the control with that key, for the tour and the Help menu.
        tip_win    the tooltip window in view, or None.
        tip_job    the Tk timer that is waiting to show a tooltip, or None.
        steps, i   the steps of the running tour and the number of the step in view.
                   steps is None when no tour runs.
        card       the frame with the text of the tour step, or None.
        edges      the four thin yellow frames that mark the control of the tour step.
        tips_on    the Tk variable of the "Picture tips" check box.
    """

    def __init__(self, app, core):
        """Prepare the help. app is the App object. core holds the names of microview/app.py (see Demos).

        The window does not exist yet at this point. Only app.root and app.cfg are used.
        """
        self.app, self.root = app, app.root
        self.demos = Demos(core)
        self.zoom = max(1.0, self.root.winfo_fpixels("1i") / 96)
        self.targets = {}
        self.tip_win = self.tip_job = None
        self.steps, self.i = None, 0
        self.card = None
        self.edges = []
        self.tips_on = tk.BooleanVar(value=app.cfg["tips"])
        self.root.bind("<Configure>", self._moved, add="+")

    # ---- moving pictures
    def _picture(self, name, t):
        """Return frame t of the animation name as a Tk picture, enlarged for the screen scale."""
        im = self.demos.frame(name, t)
        if self.zoom > 1:
            im = cv2.resize(im, None, fx=self.zoom, fy=self.zoom, interpolation=cv2.INTER_CUBIC)
        return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)))

    def _use_context(self, name):
        """Animate the user's own picture and settings, where the animation allows it.

        name is the animation that is going to play. The sample board stays in use when:
        - the animation needs something that is on the board (ON_SAMPLE),
        - there is no camera picture yet, or it is black,
        - a compare animation is asked for and the user has set no reference.
        An animation in RAW gets the picture from before the adjustments, together with the
        user's adjustments, and applies them itself. So "Brightness" moves from the user's
        own setting. The other animations get the adjusted picture and neutral adjustments.
        An opened picture that is shown without adjustments is animated with neutral ones too.
        """
        d, a = self.demos, self.app
        compare = name in ("compare", "blink", "cmp_pos")
        d.use_sample()
        if name in ON_SAMPLE or a.eng.oriented is None or (compare and a.eng.ref is None):
            return
        still = a.review is not None and not a.eng.still_adjust
        adj = dict(d.c.DEFAULT_ADJ) if still else a.eng.adj
        raw = name in RAW
        img = a.eng.oriented if raw else a.eng.plain
        if img.mean() < 3:                # nothing to see yet
            return
        d.use_live(img, adj if raw else {**d.c.DEFAULT_ADJ}, a.eng.ref if compare else None, a.unit.get(),
                   a.mmpp(), a.color.get())
        d.cmp_mode = a.cmp.get()

    def situation(self, key):
        """One line about how things stand right now, or an empty string.

        key is the key of the control in TIPS. The line is shown in yellow at the bottom of
        the tooltip. It tells the user the present value of a slider, or why a control does
        not do what it normally does (for example: not calibrated, so sizes show in pixels).
        """
        a, e = self.app, self.app.eng
        if key in e.adj and key in a.sliders:
            v, n = e.adj[key], self.demos.c.DEFAULT_ADJ[key]
            return f"Now {v:.2f}" + (" (normal)" if abs(v - n) < 0.005 else f", normal is {n:.2f}")
        if key in ("Distance", "Rectangle", "Circle", "Area", "units", "Scale bar (needs calibration)",
                   "Calibrate…", "cal_list", "Copy values") and a.mmpp() is None:
            return (a.cal_problem() if a.review is None else "") or "Not calibrated yet, so sizes show in pixels."
        if key in ("Calibrate…", "cal_list") and a.mmpp():
            return f"In use: 1 mm = {1 / a.mmpp():.0f} px"
        if key == "Freeze" and e.still is not None:
            return "Not live right now. Click to go back to the live view."
        if key == "Record" and e.writer is not None:
            return "Recording now. Click to stop and save."
        if key in ("Undo", "Clear marks"):
            return f"{len(a.marks)} mark{'' if len(a.marks) == 1 else 's'} on this picture."
        if key in ("compare_mode", "compare_pos") and e.ref is None:
            return "No reference set yet, so these are example pictures."
        if key in ("PASS", "FAIL", "CHECK") and not a.part.get().strip():
            return "Type a part name first."
        if key == "Start focus stack" and a.stack is not None:
            return f"{len(a.stack['frames'])} pictures taken so far. Click to merge them."
        if key == "Start stitching" and a.stitch is not None:
            return f"{a.stitch['st'].pieces} pieces joined so far. Click to finish."
        if key == "Start time-lapse" and a.lapse:
            return f"{a.lapse['n']} taken, {a.lapse['left']} to go. Click to stop."
        if key == "Start watching" and a.watch:
            return f"{a.watch.saved} saved so far. Click to stop."
        if key == "view_mode":
            return f"Now: {e.adj['mode']}"
        return ""

    def _animate(self, label, name, n=0):
        """Loop one animation on a label until that label is gone.

        label  the Tk label that shows the picture.
        name   the animation.
        n      the frame counter. The function plans its own next call with n + 1.

        The loop needs no stop call. It ends by itself when the tooltip or the tour card
        that holds the label is destroyed. The picture is kept in label.photo, or Tk
        shows nothing.
        """
        if not label.winfo_exists():
            return
        label.photo = self._picture(name, n % 60 / 60)      # 60 steps of 70 ms: about 4 s
        label.config(image=label.photo)
        label.after(70, self._animate, label, name, n + 1)

    def _cancel(self, job):
        """Cancel a Tk timer. It is not an error when the timer has run already or the window is gone."""
        try:
            self.root.after_cancel(job)
        except (tk.TclError, ValueError):
            pass

    # ---- tooltips
    def tip(self, widget, key, register=True):
        """Give a control its tooltip. The app calls this for every control it makes.

        widget    the control.
        key       its key in TIPS. A key that is not in TIPS is ignored: no tip.
        register  False for an extra widget of the same control (the name above a slider,
                  each picture of the gallery). Such a widget shows the tip, but the tour
                  keeps pointing at the main widget.

        The key is also stored on the widget as help_key, where topic() finds it for F1.
        The mouse bindings are added to the ones the widget already has (add="+").
        """
        if key not in TIPS:
            return
        widget.help_key = key
        if register:
            self.targets[key] = widget
        widget.bind("<Enter>", lambda e: self._arm(widget, key), add="+")
        for ev in ("<Leave>", "<Button>", "<Destroy>"):
            widget.bind(ev, lambda e: self.hide_tip(), add="+")

    def _arm(self, widget, key):
        """The mouse came onto a control: show its tip after 0.6 s, unless the mouse leaves first.

        No tip is planned while tips are switched off or a tour runs.
        """
        self.hide_tip()
        if self.tips_on.get() and self.steps is None:
            self.tip_job = self.root.after(600, self.show_tip, widget, key)

    def hide_tip(self):
        """Remove the tooltip in view, and cancel one that is waiting to show."""
        if self.tip_job:
            self._cancel(self.tip_job)
        if self.tip_win:
            self.tip_win.destroy()
        self.tip_job = self.tip_win = None

    def show_tip(self, widget, key):
        """Show the tooltip of a control now.

        The tip is a small window without a title bar that stays on top. It is built while
        hidden, so its size is known before it gets its place. The place:
        - for a control in the side panel: to the left of the panel, so the tip never covers
          the controls the user is working with,
        - for other controls: below the control, or above it when there is no room below.
        Last, the position is limited so the whole tip is on the screen.
        """
        self.hide_tip()
        if not widget.winfo_exists():
            return
        title, text, demo = TIPS[key]
        now = self.situation(key)
        win = self.tip_win = tk.Toplevel(self.root, bg=EDGE)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        body = tk.Frame(win, bg=CARD, padx=10, pady=8)
        body.pack(padx=1, pady=1)
        self._content(body, title, text, demo, now)
        win.update_idletasks()
        w, h, side = win.winfo_reqwidth(), win.winfo_reqheight(), self.app.side
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        if str(widget).startswith(str(side)):               # beside the panel, never over it
            x = side.winfo_rootx() - w - 8
        elif y + widget.winfo_height() + h + 8 > self.root.winfo_rooty() + self.root.winfo_height():
            y -= h + 8
        else:
            y += widget.winfo_height() + 8
        left, top = self.root.winfo_vrootx(), self.root.winfo_vrooty()
        right = max(self.root.winfo_screenwidth(), self.root.winfo_rootx() + self.root.winfo_width())
        bottom = max(self.root.winfo_screenheight(), self.root.winfo_rooty() + self.root.winfo_height())
        win.geometry(f"+{max(left, min(x, right - w))}+{max(top, min(y, bottom - h - 8))}")
        win.deiconify()

    def _content(self, body, title, text, demo, now=""):
        """Fill a tip or a tour card: the title, the animation, the text and the line about the present state.

        body  the frame to fill.
        demo  the name of the animation, or None for no animation.
        now   the line from situation(), or "" for none.

        The text is wrapped at the width of the animation, so all cards have one width.
        """
        width = int(W * self.zoom)
        tk.Label(body, text=title, bg=CARD, fg=ACC, font=("Segoe UI Semibold", 11), anchor="w",
                 wraplength=width, justify="left").pack(fill="x")
        if demo:
            pic = tk.Label(body, bg=CARD, bd=0)
            pic.pack(pady=(6, 4))
            self._use_context(demo)
            self._animate(pic, demo)
        tk.Label(body, text=text, bg=CARD, fg=FG, font=("Segoe UI", 9), wraplength=width, justify="left",
                 anchor="w").pack(fill="x", pady=(2, 0))
        if now:
            tk.Label(body, text=now, bg=CARD, fg=NOW, font=("Segoe UI", 9), wraplength=width, justify="left",
                     anchor="w").pack(fill="x", pady=(4, 0))

    # ---- tour
    @property
    def touring(self):
        """True while a tour runs."""
        return self.steps is not None

    def start(self, tab=None):
        """Full tour, or only the steps for one tab.

        tab  the number of a tab in the side panel, or None for the full tour.

        Leaves full screen first, because the tour points at controls that full screen
        hides. It also notes in the settings that the tour has run, so the app does not
        start it by itself at the next launch.
        """
        self.end()
        if self.app.is_full:
            self.app.fullscreen()
        self.app.cfg["toured"] = True
        self.steps, self.i = [s for s in TOUR if tab is None or s[0] == tab], 0
        self._show()

    def go(self, d):
        """Move d steps in the tour: 1 for Next, -1 for Back. Going past the last step ends the tour.

        The Left and Right keys also call this. It does nothing when no tour runs.
        """
        if not self.touring:
            return
        self.i += d
        if self.i >= len(self.steps):
            return self.end()
        self.i = max(0, self.i)
        self._show()

    def end(self):
        """End the tour and remove its card and frame. Safe to call when no tour runs."""
        self.steps = None
        self._clear()

    def _clear(self):
        """Remove the card and the yellow frame of the tour step in view."""
        for w in [self.card, *self.edges]:
            if w is not None:
                w.destroy()
        self.card, self.edges = None, []

    def _target(self):
        """Return the control that the tour step in view points at."""
        key = self.steps[self.i][1]
        return self.app.cv if key == "canvas" else self.targets[key]

    def _show(self):
        """Build the tour step in view: open its tab, then make the yellow frame and the card.

        The card and the frame are plain frames placed over the main window, not windows of
        their own. So the app stays usable during the tour, and they move with the window.
        _place() gives them their positions.
        """
        self.hide_tip()
        self._clear()
        tab, _, title, text, demo = self.steps[self.i]
        if tab is not None:
            self.app.side.select(tab)
        self.root.update_idletasks()
        self.edges = [tk.Frame(self.root, bg=NOW) for _ in range(4)]
        self.card = tk.Frame(self.root, bg=EDGE)
        body = tk.Frame(self.card, bg=CARD, padx=14, pady=12)
        body.pack(padx=2, pady=2)
        self._content(body, title, text, demo)
        n = len(self.steps)
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", pady=(12, 0))
        self.b_end = self.app.button(row, "End tour", self.end)
        self.b_end.pack(side="left")
        last = self.i == n - 1
        self.b_next = self.app.button(row, "Finish" if last else "Next", lambda: self.go(1),
                                      "Go.TButton")
        self.b_next.pack(side="right")
        if n > 1:
            if self.i:
                self.app.button(row, "Back", lambda: self.go(-1)).pack(side="right", padx=4)
            tk.Label(body, text=f"{self.i + 1} of {n}   (arrow keys work too)", bg=CARD, fg=DIM,
                     font=("Segoe UI", 8)).pack(anchor="w", pady=(8, 0))
        self._place()

    def _moved(self, e):
        """The main window moved or changed size: hide the tooltip and put the tour card in place again.

        Tk sends this event for every widget inside the window too. Only the event of the
        window itself counts.
        """
        if e.widget is self.root:
            self.hide_tip()
            if self.touring:
                self.root.after_idle(self._place)

    def _place(self):
        """Put the yellow frame round the control, and the card next to it.

        All positions are in pixels inside the main window. The position of the control on
        the screen, minus the position of the window on the screen, gives that.
        """
        if not self.touring or self.card is None:
            return
        # update_idletasks() lets Tk finish its layout, so the sizes below are right. It can
        # also run other waiting work that ends the tour, so the card is checked again after it.
        self.root.update_idletasks()
        if self.card is None:
            return
        # (x0, y0)-(x1, y1) is the box of the frame: the control plus a margin m. The frame
        # is four thin bars of width b: top, bottom, left and right. For the canvas the
        # margin is negative, so the bars lie just inside the picture area.
        t, r = self._target(), self.root
        x, y = t.winfo_rootx() - r.winfo_rootx(), t.winfo_rooty() - r.winfo_rooty()
        w, h, m, b = t.winfo_width(), t.winfo_height(), 4, 3
        if t is self.app.cv:
            m = -b
        x0, y0, x1, y1 = x - m, y - m, x + w + m, y + h + m
        sides = ((x0 - b, y0 - b, x1 - x0 + 2 * b, b), (x0 - b, y1, x1 - x0 + 2 * b, b),
                 (x0 - b, y0, b, y1 - y0), (x1, y0, b, y1 - y0))
        for e, (ex, ey, ew, eh) in zip(self.edges, sides):
            e.place(x=ex, y=ey, width=ew, height=eh)
            e.lift()
        # The place of the card: in the middle of the picture for a canvas step, to the left
        # of the side panel for a control in the panel, above a control in the lower half of
        # the window, and below a control in the upper half. Then it is limited to the window.
        cw, ch, rw, rh = self.card.winfo_reqwidth(), self.card.winfo_reqheight(), r.winfo_width(), r.winfo_height()
        side = self.app.side
        if t is self.app.cv:
            cx, cy = x + (w - cw) / 2, y + (h - ch) / 2
        elif str(t).startswith(str(side)):
            cx, cy = side.winfo_rootx() - r.winfo_rootx() - cw - 14, y - 20
        elif y > rh / 2:
            cx, cy = x + 20, y - ch - 14
        else:
            cx, cy = x, y + h + 14
        self.card.place(x=max(8, min(cx, rw - cw - 8)), y=max(8, min(cy, rh - ch - 8)))
        self.card.lift()

    # ---- menu
    def menu(self):
        """Show the Help menu under the Help button.

        The entries: the guide, the full tour, the tour of the open tab and the shortcuts.
        Below a line: the version of the app, the check for a newer version, and the
        switch for the check at each start.
        """
        m = tk.Menu(self.root, tearoff=0, bg=CARD, fg=FG, activebackground=GO, activeforeground=GO_TEXT, bd=0)
        tab = self.app.side.index("current")
        m.add_command(label="Guide with pictures", command=self.open_guide)
        m.add_command(label="Take the full tour", command=self.start)
        m.add_command(label=f"Tour of the {self.app.side.tab(tab, 'text')} tab", command=lambda: self.start(tab))
        m.add_command(label="Keyboard shortcuts", command=self.app.shortcuts)
        m.add_separator()
        m.add_command(label=f"Micro View {__version__}", state="disabled")
        m.add_command(label="Check for a new version", command=lambda: self.app.check_update(manual=True))
        auto = tk.BooleanVar(value=self.app.cfg["update_check"])
        m.add_checkbutton(label="Check at each start", variable=auto, selectcolor=FG,
                          command=lambda: self.app.cfg.update(update_check=auto.get()))
        m.auto_var = auto                 # keep the variable alive as long as the menu
        b = self.targets["Help"]
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def topic(self):
        """Guide section that fits what the user is doing: tour step, control under the mouse, tool, then tab.

        Returns the id of a section in docs/guide.html. The search, in order:
        1. The control of the tour step in view.
        2. The widget under the mouse, then its parents one by one, until one has a
           help_key. On the row of tab names of the side panel: the tab under the mouse.
        3. With the mouse over the picture or over nothing special: a one-time mouse job, a
           running time-lapse or focus stack, or the chosen tool.
        4. Over the picture with no tool in use: opened pictures, or "status" when the
           camera is not connected, or else the start section.
        5. Anywhere else: the section of the tab that is open.
        """
        a, side = self.app, self.app.side
        if self.touring and self.steps[self.i][1] != "canvas":
            return anchor(self.steps[self.i][1])
        x, y = self.root.winfo_pointerxy()
        try:
            w = self.root.winfo_containing(x, y)
        except KeyError:                  # an open drop-down list
            w = None
        while w is not None and w is not self.root:
            if getattr(w, "help_key", None):
                return anchor(w.help_key)
            if w is side:
                try:
                    i = side.index(f"@{x - side.winfo_rootx()},{y - side.winfo_rooty()}")
                    return "tab-" + side.tab(i, "text").lower()
                except tk.TclError:
                    break
            if w is a.cv:
                break
            w = w.master
        if a.special:
            return anchor("Calibrate…" if a.special == "calibrate" else "Pick white…")
        if a.lapse:
            return anchor("Start time-lapse")
        if a.stack is not None:
            return anchor("Start focus stack")
        if a.stitch is not None:
            return anchor("Start stitching")
        if a.watch:
            return anchor("Start watching")
        if a.tool.get() != "Pan":
            return anchor(a.tool.get())
        if w is a.cv:
            if a.review is not None:
                return anchor("Open…")
            return "status" if not a.cam.connected else "start"
        return "tab-" + side.tab("current", "text").lower()

    def open_guide(self, topic=""):
        """Open the guide in the browser, at one section when given.

        topic  the id of a section in the guide, or "" for the top of the guide.

        To open one section, the function writes a very small page in the temporary folder.
        That page sends the browser on to the guide with "#section" at the end of the
        address. It also has a normal link, for a browser that does not follow by itself.
        """
        self.hide_tip()
        if not GUIDE.exists():
            messagebox.showerror("Micro View", f"The guide is missing. It should be here:\n\n{GUIDE}")
            return
        target = GUIDE
        if topic:                         # the system drops "#section" when opening a file, so go through a tiny page
            target = Path(tempfile.gettempdir()) / "micro_view_help.html"
            target.write_text(f'<!doctype html><meta charset="utf-8"><title>Micro View help</title>'
                              f'<meta http-equiv="refresh" content="0;url={GUIDE.as_uri()}#{topic}">'
                              f'<a href="{GUIDE.as_uri()}#{topic}">Open the guide</a>', "utf-8")
        try:
            paths.open_path(target)
        except OSError as e:
            messagebox.showerror("Micro View", f"Could not open the guide: {e}")

    def f1(self):
        """The F1 key: open the guide at the section that fits what the user is doing."""
        self.open_guide(self.topic())
