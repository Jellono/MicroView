"""Tooltips with moving pictures, the guided tour and the Help menu for Micro View.

demo_frame() draws every animation. The tooltips, the tour and the pictures in
help/guide.html all come from it, so they always match each other.
"""
import math
import os
import re
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

def anchor(key):
    """Id of a control's entry in the guide."""
    return "c-" + re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")


GUIDE = Path(__file__).resolve().parent / "help" / "guide.html"
W, H = 260, 146                           # animation size
MM = 0.1                                  # the sample board is 26 mm wide
YELLOW = "#ffd23f"
CARD, EDGE, FG, DIM, ACC = "#1c2329", "#35c2a1", "#dfe7ec", "#a3b1bb", "#35c2a1"
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ------------------------------------------------------------ sample picture
def sample_scene(scale=1, missing=False):
    """A drawn circuit board with a millimetre ruler, W x H times scale (BGR)."""
    s = scale
    im = np.full((H * s, W * s, 3), (62, 96, 30), np.uint8)

    def box(x0, y0, x1, y1, col):
        cv2.rectangle(im, (int(x0 * s), int(y0 * s)), (int(x1 * s) - 1, int(y1 * s) - 1), col, -1)

    def trace(*pts):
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
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _wave(t):
    return 0.5 - 0.5 * math.cos(2 * math.pi * t)


def _label(im, text, pos="bottom"):
    (w, h), _ = cv2.getTextSize(text, FONT, 0.42, 1)
    y = H - 8 if pos == "bottom" else 16
    x = (W - w) // 2
    cv2.rectangle(im, (x - 6, y - h - 5), (x + w + 6, y + 6), (24, 20, 16), -1)
    cv2.putText(im, text, (x, y), FONT, 0.42, (235, 240, 240), 1, cv2.LINE_AA)


def _cursor(im, p, down=False):
    x, y = int(p[0]), int(p[1])
    if down:
        cv2.circle(im, (x, y), 9, (63, 210, 255), 2, cv2.LINE_AA)
    pts = np.int32([(x, y), (x, y + 16), (x + 4, y + 12), (x + 7, y + 18), (x + 10, y + 17), (x + 7, y + 11),
                    (x + 12, y + 11)])
    cv2.fillPoly(im, [pts], (255, 255, 255), cv2.LINE_AA)
    cv2.polylines(im, [pts], True, (0, 0, 0), 1, cv2.LINE_AA)


def _view(im, scale, cx, cy):
    m = np.float32([[scale, 0, W / 2 - cx * scale], [0, scale, H / 2 - cy * scale]])
    return cv2.warpAffine(im, m, (W, H), flags=cv2.INTER_LINEAR, borderValue=(11, 9, 7))


class Demos:
    """Draws animation frames with the app's own image and measuring functions."""

    def __init__(self, core):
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
        """Show the user's own picture. img has no adjustments yet; they are applied from adj."""
        self.use_sample()
        h, w = img.shape[:2]
        cw, ch = (w, round(w * H / W)) if w * H <= h * W else (round(h * W / H), h)
        x, y = (w - cw) // 2, (h - ch) // 2

        def small(im, k=1):
            return cv2.resize(im[y:y + ch, x:x + cw], (W * k, H * k), interpolation=cv2.INTER_AREA)
        self.live, self.adj, self.unit, self.color = True, adj, unit, color
        self.good = self.bad = small(img)
        self.big = small(img, 2)
        self.px = cw / W                  # camera pixels per animation pixel
        self.mmpp = mmpp                  # per camera pixel; None when not calibrated
        if ref is not None and ref.shape == img.shape:
            self.good, self.ref_live = small(ref), True

    def _marks(self, im, marks, unit=None, mmpp=0):
        """Draw marks with their labels beside the shape, so the drawing stays visible."""
        c = self.c
        unit, mmpp = unit or self.unit, self.mmpp if mmpp == 0 else mmpp
        items = []
        for m in marks:
            real = {**m, "pts": [(a * self.px, b * self.px) for a, b in m["pts"]]}
            words = [p[2] for p in c.primitives(real, mmpp, unit) if p[0] == "text" and p[2]]
            shapes = [p for p in c.primitives(m, mmpp, unit) if p[0] != "text"]
            items.append((self.color, shapes))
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
        kind, path = PATHS[name]
        seg = min(t / 0.62, 1) * (len(path) - 1)
        i = min(int(seg), len(path) - 2)
        k = _ease((seg - i) * 1.25)
        cur = tuple(a + (b - a) * k for a, b in zip(path[i], path[i + 1]))
        done = t >= 0.62
        im = self.good.copy()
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
        """Animation `name` at time t (0..1) as a W x H BGR picture."""
        c, g, wv = self.c, self.good, _wave(t)
        base = self.adj
        if name in PATHS:
            return self._path(name, t)
        ranges = {"brightness": (-0.35, 0.35), "contrast": (0.4, 2.2), "gamma": (0.4, 2.4), "saturation": (0, 2.6),
                  "sharpen": (0, 3), "clahe": (0, 6)}
        if name in ranges:
            lo, hi = ranges[name]
            v = lo + (hi - lo) * wv
            src = cv2.GaussianBlur(g, (0, 0), 1.2) if name == "sharpen" and not self.live else g
            im = c.adjust(src, {**base, name: v}).copy()    # adjust may return its input
            _label(im, f"{v:.2f}   (yours: {self.adj[name]:.2f})" if self.live else f"{v:.2f}")
            return im
        if name == "denoise":
            im = np.clip(g + self.noise * (1 - 0.92 * wv), 0, 255).astype(np.uint8)
            im = c.adjust(im, base).copy()
            _label(im, "Less noise" if wv > 0.5 else "Noisy")
            return im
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
        if name == "modes":
            mode = c.MODES[int(t * len(c.MODES)) % len(c.MODES)]
            im = c.adjust(g, {**base, "mode": mode}).copy()
            _label(im, mode + ("  (yours)" if self.live and mode == self.adj["mode"] else ""))
            return im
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
        if name in ("bar", "cross", "grid"):
            im = g.copy()
            if name == "bar" and not self.live:   # hide the ruler so the scale bar is easy to see
                im[118:] = (62, 96, 30)
            if t > 0.35:
                it = c.guides((0, 0, W, H), (W, H), self.mmpp and self.mmpp * self.px, self.unit, {name: True})
                im = c.burn(im, c.render_overlay((W, H), [(ACC, it)]))
            return im
        if name == "Note":
            im = g.copy()
            k = _ease(t / 0.35)
            if t > 0.45:
                word = "Check this joint"
                im = self._marks(im, [{"type": "Note", "pts": [(150, 102)], "text":
                                       word[:max(1, int((t - 0.45) / 0.3 * len(word)))]}])
            _cursor(im, (60 + 90 * k, 60 + 42 * k), 0.35 < t < 0.5)
            return im
        if name in ("undo", "clear", "copy", "colours"):
            marks = [{"type": "Distance", "pts": [(78, 56), (154, 56)]},
                     {"type": "Rectangle", "pts": [(178, 48), (226, 74)]}]
            if name == "colours":
                cols = ("#ffd23f", "#ff5d5d", "#4de1ff", "#7dff6b", "#ffffff")
                self.color, old = cols[int(t * 5) % 5], self.color
                im = self._marks(g, marks[:1])
                self.color = old
                return im
            if t > 0.5 and name != "copy":
                marks = marks[:1] if name == "undo" else []
            im = self._marks(g, marks).copy()
            if name == "copy" and t > 0.45:
                _label(im, "Copied: paste into a spreadsheet")
            return im
        if name == "units":
            u = list(c.UNITS)[int(t * 4) % 4]
            return self._marks(g, [{"type": "Distance", "pts": [(78, 56), (154, 56)]}], unit=u)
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
        if name in ("compare", "blink", "reference"):
            if name == "reference":
                im = (g if t < 0.5 else self.bad).copy()
                _label(im, "1. Known good part = reference" if t < 0.5 else "2. Swap in the part to check")
                return im
            mode = c.COMPARE[1:][min(3, int(t * 4))] if name == "compare" else "Split"
            if mode == "Blink":
                im = (g if int(t * 24) % 2 else self.bad).copy()
            else:
                im = c.compare(self.bad, g, mode, 0.25 + 0.6 * ((t * 4) % 1) if mode == "Split" else 0.5).copy()
            _label(im, mode)
            return im
        if name == "cmp_pos":
            mode = self.cmp_mode if self.ref_live and self.cmp_mode in ("Blend", "Difference") else "Split"
            im = c.compare(self.bad, g, mode, 0.1 + 0.85 * wv).copy()
            _label(im, "Reference | this part" if mode == "Split" else mode)
            return im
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


YELLOW_BGR = (63, 210, 255)

# ------------------------------------------------------------ tooltip texts
# control -> (title, explanation, animation or None)
TIPS = {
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
    "Help": ("Help  (F1)", "Opens the guide, the tours and the shortcut list. F1 jumps straight to help for whatever the "
             "mouse is over.", None),
    "Tour": ("Tour", "Shows every feature step by step. Run it again whenever you like.", "Distance"),
    "Picture tips": ("Picture tips", "Turns these pop-up tips on or off.", None),
    "focus_meter": ("Focus meter", "Turn the focus wheel until the bar is as long as it gets. Click the bar to start "
                    "over with a new part.", "focus"),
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
    "cal_list": ("Saved calibrations", "Choose the one that matches your current focus and stand height.", None),
    "Calibrate…": ("Calibrate", "Click this, drag along a ruler, then type the real length. Do it again whenever the "
                   "focus or stand height changes.", "calibrate"),
    "Remove": ("Remove calibration", "Deletes the calibration selected above.", None),
    "units": ("Units", "Switch at any time. Existing measurements convert by themselves.", "units"),
    "Scale bar (needs calibration)": ("Scale bar", "Shows real size on screen and in saved pictures.", "bar"),
    "Crosshair": ("Crosshair  (C)", "Marks the exact centre, handy for lining parts up.", "cross"),
    "Grid": ("Grid  (G)", "Evenly spaced lines. In real units once you've calibrated.", "grid"),

    "device": ("Camera", "Auto always finds the microscope and never opens a webcam.", None),
    "resolution": ("Resolution", "1920x1080 shows the most detail. Each calibration only works at the resolution it "
                   "was made in.", None),
    "PNG (best quality)": ("PNG", "Keeps every detail. Best for measuring later.", None),
    "JPG (smaller)": ("JPG", "Smaller files with a tiny loss of detail.", None),
    "Include marks and scale bar": ("Include marks", "Draws your measurements and scale bar into saved pictures and "
                                    "videos.", "bar"),
    "Also save a copy without marks": ("Clean copy", "Saves a second, unmarked picture with _clean in its name.",
                                       None),
    "Snapshot in 3 s (no shake)": ("Snapshot timer", "Gives you three seconds to let go, so the picture isn't "
                                   "shaken.", "timer"),
    "Open folder": ("Open folder", "Shows your saved pictures and videos.", None),
    "Change folder…": ("Change folder", "Choose where pictures and videos are saved.", None),
    "lapse_every": ("Seconds between pictures", "0.5 or more.", None),
    "lapse_count": ("Number of pictures", "The time-lapse stops by itself after this many.", None),
    "Start time-lapse": ("Time-lapse", "Takes a picture every few seconds, then joins them into a video. Good for "
                         "slow changes such as corrosion or drying.", "lapse"),
    "Start focus stack": ("Focus stack", "Start, turn the focus slowly from the bottom of the part to the top, then "
                          "finish. Keep the part still.", "stack"),

    "part": ("Part name", "A name or serial number. It goes into the log and the file name.", None),
    "notes": ("Notes", "What you saw. Saved with the next result.", None),
    "PASS": ("PASS", "Logs a good part and saves its picture.", "pass"),
    "FAIL": ("FAIL", "Logs a bad part and saves its picture.", "pass"),
    "CHECK": ("CHECK", "Logs a part you want to look at again.", "pass"),
    "Create and open report": ("Report", "Makes a page with every logged part, its picture and result. You can print "
                               "it from the browser.", "report"),

    "Use current view": ("Set the reference", "Put a known good part under the lens and click this. Then swap in the "
                         "part you want to check.", "reference"),
    "Load…": ("Load a reference", "Uses a saved picture of a good part.", None),
    "Clear": ("Clear the reference", "Switches comparing off.", None),
    "compare_mode": ("Compare style", "Line the parts up in Split or Blend first. Then Difference and Blink make "
                     "changes jump out.", "compare"),
    "compare_pos": ("Compare amount", "Moves the split line, or sets how strong the blend or difference is.",
                    "cmp_pos"),
}

# (tab number or None, control to point at, title, text, animation)
TOUR = [
    (None, "canvas", "Welcome to Micro View", "This tour shows you everything the app can do. Use Next or the arrow keys, "
     "or press Esc to stop. You can keep using the app while it runs.", "Distance"),
    (None, "canvas", "The live picture", "This is what the microscope sees. Turn the mouse wheel to zoom in on a spot, "
     "and drag with the right button to move around. Try it now.", "zoom"),
    (None, "focus_meter", "Get it sharp", "Turn the focus wheel on the microscope and watch this bar. When it stops "
     "getting longer, you're in focus.", "focus"),
    (None, "Freeze", "Freeze", "Press Space to hold the picture still, and Space again to go live. Freezing first makes "
     "measuring much easier.", "freeze"),
    (None, "Snapshot", "Take a picture", "Press S to save what you see, with your measurements on it.", "snap"),
    (None, "gallery", "Your pictures", "Snapshots appear along the bottom. Click one to open it, and press L to return "
     "to the live view.", None),
    (None, "Record", "Record video", "Press V to start and again to stop.", "record"),
    (None, "Rotate", "Turn the picture", "Rotate, Mirror and Flip help when the part is the wrong way round.", "Rotate"),
    (0, "brightness", "Improve the picture", "These sliders change brightness, contrast and colour as you watch. "
     "Double-click a slider to reset it.", "contrast"),
    (0, "Pick white…", "Fix the colours", "If whites look tinted, click Pick white, then click something white in the "
     "picture.", "white"),
    (0, "view_mode", "Other ways to look", "Try Negative, False colour or Edges to bring out faint markings and cracks.",
     "modes"),
    (0, "Focus peaking (sharp edges in red)", "Focus peaking", "Paints the sharp parts red, so you can see exactly what "
     "is in focus.", "peaking"),
    (1, "Calibrate…", "Calibrate first", "To get real sizes, put a ruler under the lens. Click Calibrate, drag along a "
     "known length and type it in. Repeat this whenever the focus or stand height changes.", "calibrate"),
    (1, "Distance", "Measure a distance", "Pick Distance, hold the button on one edge and drag to the other. Hold Shift "
     "for a straight line.", "Distance"),
    (1, "Circle", "Circles and boxes", "For a circle, start in the centre and drag to the edge. For a rectangle, drag "
     "corner to corner.", "Circle"),
    (1, "Angle", "Angles", "Click three points: one end, the corner, the other end.", "Angle"),
    (1, "Area", "Any shape", "Click around the outline and double-click to finish.", "Area"),
    (1, "Note", "Arrows and notes", "Point things out and add text. Undo removes the last mark.", "Arrow"),
    (1, "Scale bar (needs calibration)", "Guides", "Show a scale bar, crosshair or grid over the picture.", "bar"),
    (2, "Snapshot in 3 s (no shake)", "Saving pictures", "Choose the file type and folder here. The timer gives the "
     "stand a moment to stop shaking.", "timer"),
    (2, "Start time-lapse", "Time-lapse", "Set how often and how many, then start. You get the pictures and a video.",
     "lapse"),
    (2, "Start focus stack", "Tall parts", "Start, slowly turn the focus from bottom to top, then finish. You get one "
     "picture that is sharp all over.", "stack"),
    (3, "part", "Inspect parts", "Type a part name and any notes.", None),
    (3, "PASS", "Pass or fail", "One click saves the picture and logs the result.", "pass"),
    (3, "Create and open report", "Report", "Turns the log into a page you can print or share.", "report"),
    (4, "Use current view", "Compare with a good part", "Put a known good part under the lens and click Use current "
     "view. Then swap in the part you want to check.", "reference"),
    (4, "compare_mode", "Spot the difference", "Split and Blend help you line the parts up. Difference and Blink show "
     "what changed.", "compare"),
    (None, "Picture tips", "Picture tips", "Rest the mouse on any control for a tip like this, shown on your own live "
     "picture. Untick this box if you'd rather not see them.", "brightness"),
    (None, "Help", "Help when you need it", "Press F1 at any time. The guide opens at whatever the mouse is over or the "
     "tool you're using.", None),
    (None, "Tour", "That's everything", "Click here to run this tour again.", None),
]


# Animations that need the example board to make sense (a ruler, a tint, a missing part, two focus heights)
ON_SAMPLE = {"calibrate", "white", "stack", "reference", "report", "pass"}
# Animations that start from the picture before adjustments, and apply the user's settings themselves
RAW = {"brightness", "contrast", "gamma", "saturation", "sharpen", "clahe", "denoise", "autowhite", "modes", "peaking",
       "hist"}


# ------------------------------------------------------------ user interface
class Help:
    def __init__(self, app, core):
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
        im = self.demos.frame(name, t)
        if self.zoom > 1:
            im = cv2.resize(im, None, fx=self.zoom, fy=self.zoom, interpolation=cv2.INTER_CUBIC)
        return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)))

    def _use_context(self, name):
        """Animate the user's own picture and settings, where the animation allows it."""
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
        """One line about how things stand right now, or an empty string."""
        a, e = self.app, self.app.eng
        c = a.cfg["cals"].get(a.cal.get())
        if key in e.adj and key in a.sliders:
            v, n = e.adj[key], self.demos.c.DEFAULT_ADJ[key]
            return f"Now {v:.2f}" + (" (normal)" if abs(v - n) < 0.005 else f", normal is {n:.2f}")
        if key in ("Distance", "Rectangle", "Circle", "Area", "units", "Scale bar (needs calibration)",
                   "Calibrate…", "cal_list", "Copy values") and a.mmpp() is None:
            return (f"'{a.cal.get()}' was made at {c['res']}, so sizes show in pixels now." if c and a.review is None
                    else "Not calibrated yet, so sizes show in pixels.")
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
        if key == "Start time-lapse" and a.lapse:
            return f"{a.lapse['n']} taken, {a.lapse['left']} to go. Click to stop."
        if key == "view_mode":
            return f"Now: {e.adj['mode']}"
        return ""

    def _animate(self, label, name, n=0):
        """Loop one animation on a label until that label is gone."""
        if not label.winfo_exists():
            return
        label.photo = self._picture(name, n % 60 / 60)      # 60 steps of 70 ms: about 4 s
        label.config(image=label.photo)
        label.after(70, self._animate, label, name, n + 1)

    def _cancel(self, job):
        try:
            self.root.after_cancel(job)
        except (tk.TclError, ValueError):
            pass

    # ---- tooltips
    def tip(self, widget, key, register=True):
        if key not in TIPS:
            return
        widget.help_key = key
        if register:
            self.targets[key] = widget
        widget.bind("<Enter>", lambda e: self._arm(widget, key), add="+")
        for ev in ("<Leave>", "<Button>", "<Destroy>"):
            widget.bind(ev, lambda e: self.hide_tip(), add="+")

    def _arm(self, widget, key):
        self.hide_tip()
        if self.tips_on.get() and self.steps is None:
            self.tip_job = self.root.after(600, self.show_tip, widget, key)

    def hide_tip(self):
        if self.tip_job:
            self._cancel(self.tip_job)
        if self.tip_win:
            self.tip_win.destroy()
        self.tip_job = self.tip_win = None

    def show_tip(self, widget, key):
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
            tk.Label(body, text=now, bg=CARD, fg=YELLOW, font=("Segoe UI", 9), wraplength=width, justify="left",
                     anchor="w").pack(fill="x", pady=(4, 0))

    # ---- tour
    @property
    def touring(self):
        return self.steps is not None

    def start(self, tab=None):
        """Full tour, or only the steps for one tab."""
        self.end()
        if self.app.is_full:
            self.app.fullscreen()
        self.app.cfg["toured"] = True
        self.steps, self.i = [s for s in TOUR if tab is None or s[0] == tab], 0
        self._show()

    def go(self, d):
        if not self.touring:
            return
        self.i += d
        if self.i >= len(self.steps):
            return self.end()
        self.i = max(0, self.i)
        self._show()

    def end(self):
        self.steps = None
        self._clear()

    def _clear(self):
        for w in [self.card, *self.edges]:
            if w is not None:
                w.destroy()
        self.card, self.edges = None, []

    def _target(self):
        key = self.steps[self.i][1]
        return self.app.cv if key == "canvas" else self.targets[key]

    def _show(self):
        self.hide_tip()
        self._clear()
        tab, _, title, text, demo = self.steps[self.i]
        if tab is not None:
            self.app.side.select(tab)
        self.root.update_idletasks()
        self.edges = [tk.Frame(self.root, bg=YELLOW) for _ in range(4)]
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
        if e.widget is self.root:
            self.hide_tip()
            if self.touring:
                self.root.after_idle(self._place)

    def _place(self):
        """Put the yellow frame round the control, and the card next to it."""
        if not self.touring or self.card is None:
            return
        self.root.update_idletasks()
        if self.card is None:
            return
        t, r = self._target(), self.root
        x, y = t.winfo_rootx() - r.winfo_rootx(), t.winfo_rooty() - r.winfo_rooty()
        w, h, m, b = t.winfo_width(), t.winfo_height(), 4, 3
        if t is self.app.cv:
            m = -b
        x0, y0, x1, y1 = x - m, y - m, x + w + m, y + h + m
        for e, (ex, ey, ew, eh) in zip(self.edges, ((x0 - b, y0 - b, x1 - x0 + 2 * b, b), (x0 - b, y1, x1 - x0 + 2 * b, b),
                                                    (x0 - b, y0, b, y1 - y0), (x1, y0, b, y1 - y0))):
            e.place(x=ex, y=ey, width=ew, height=eh)
            e.lift()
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
        m = tk.Menu(self.root, tearoff=0, bg=CARD, fg=FG, activebackground="#1d7f69", activeforeground="#ffffff", bd=0)
        tab = self.app.side.index("current")
        m.add_command(label="Guide with pictures", command=self.open_guide)
        m.add_command(label="Take the full tour", command=self.start)
        m.add_command(label=f"Tour of the {self.app.side.tab(tab, 'text')} tab", command=lambda: self.start(tab))
        m.add_command(label="Keyboard shortcuts", command=self.app.shortcuts)
        b = self.targets["Help"]
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def topic(self):
        """Guide section that fits what the user is doing: tour step, control under the mouse, tool, then tab."""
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
        if a.tool.get() != "Pan":
            return anchor(a.tool.get())
        if w is a.cv:
            if a.review is not None:
                return anchor("Open…")
            return "status" if not a.cam.connected else "start"
        return "tab-" + side.tab("current", "text").lower()

    def open_guide(self, topic=""):
        """Open the guide in the browser, at one section when given."""
        self.hide_tip()
        if not GUIDE.exists():
            messagebox.showerror("Micro View", f"The guide is missing. It should be here:\n\n{GUIDE}")
            return
        target = GUIDE
        if topic:                         # Windows drops "#section" when opening a file, so go through a tiny page
            target = Path(tempfile.gettempdir()) / "micro_view_help.html"
            target.write_text(f'<!doctype html><meta charset="utf-8"><title>Micro View help</title>'
                              f'<meta http-equiv="refresh" content="0;url={GUIDE.as_uri()}#{topic}">'
                              f'<a href="{GUIDE.as_uri()}#{topic}">Open the guide</a>', "utf-8")
        try:
            os.startfile(target)
        except OSError as e:
            messagebox.showerror("Micro View", f"Could not open the guide: {e}")

    def f1(self):
        self.open_guide(self.topic())
