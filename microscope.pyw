"""Micro View - live viewer, measuring and inspection tool for a USB microscope.

Needs: python -m pip install opencv-python-headless numpy pillow
Put the microscope in "PC Camera" mode.
The microscope ignores the standard brightness/contrast/gain camera controls,
so every image adjustment here is done in software.
"""
import csv
import ctypes
import html
import json
import logging
import logging.handlers
import math
import os
import queue
import re
import subprocess
import sys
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

from microscope_help import Help

APP_DIR = Path(__file__).resolve().parent
SETTINGS_FILE = APP_DIR / "microscope_settings.json"
LOG_FILE = APP_DIR / "microscope.log"
MICROSCOPE_ID = "vid_349c&pid_3601"
AUTO = "Auto (microscope)"
RESOLUTIONS = ["1920x1080", "1280x720", "640x480"]
UNITS = {"mm": 1.0, "µm": 0.001, "in": 25.4, "mil": 0.0254}
REC_FPS = 25
log = logging.getLogger("microscope")

DEFAULT_ADJ = dict(brightness=0.0, contrast=1.0, gamma=1.0, saturation=1.0, sharpen=0.0,
                   denoise=0.0, clahe=0.0, wb=[1.0, 1.0, 1.0], mode="Normal",
                   peaking=False, peak_level=40.0)
MODES = ["Normal", "Greyscale", "Negative", "False colour", "Edges", "Red only", "Green only", "Blue only"]
COMPARE = ["Off", "Split", "Blend", "Difference", "Blink"]


# ------------------------------------------------------------ camera listing
def list_cameras():
    """[(name, device path)] in the same order OpenCV's DirectShow indexes use."""
    if os.name != "nt":
        return []
    ole, aut = ctypes.OleDLL("ole32"), ctypes.WinDLL("oleaut32")
    P, HR = ctypes.c_void_p, ctypes.c_long

    class GUID(ctypes.Structure):
        _fields_ = [("b", ctypes.c_ubyte * 16)]

    class VARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3), ("p", P), ("p2", P)]

    def guid(s):
        g = GUID()
        ole.CLSIDFromString(ctypes.c_wchar_p("{" + s + "}"), ctypes.byref(g))
        return g

    def call(obj, slot, types, *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(P))).contents
        return ctypes.WINFUNCTYPE(HR, P, *types)(table[slot])(obj, *args)

    aut.VariantClear.argtypes = [P]
    found = []
    try:
        ole.CoInitialize(None)
        inited = True
    except OSError:                       # already initialised in another mode: usable
        inited = False
    dev, enum = P(), P()
    try:
        ole.CoCreateInstance(ctypes.byref(guid("62BE5D10-60EB-11D0-BD3B-00A0C911CE86")), None, 1,
                             ctypes.byref(guid("29840822-5B84-11D0-BD3B-00A0C911CE86")), ctypes.byref(dev))
        cat = guid("860BB310-5D01-11D0-BD3B-00A0C911CE86")
        if call(dev, 3, (P, P, ctypes.c_ulong), ctypes.byref(cat), ctypes.byref(enum), 0) != 0:
            return []
        bag_id = guid("55272A00-42CB-11CE-8135-00AA004BB851")
        while True:
            mon = P()
            if call(enum, 3, (ctypes.c_ulong, P, P), 1, ctypes.byref(mon), None) != 0:
                break
            info, bag = [], P()
            if call(mon, 9, (P, P, P, P), None, None, ctypes.byref(bag_id), ctypes.byref(bag)) == 0:
                for prop in ("FriendlyName", "DevicePath"):
                    v = VARIANT()
                    ok = call(bag, 3, (ctypes.c_wchar_p, P, P), prop, ctypes.byref(v), None) == 0
                    info.append(ctypes.wstring_at(v.p) if ok and v.vt == 8 and v.p else "")
                    aut.VariantClear(ctypes.byref(v))
                call(bag, 2, ())
            call(mon, 2, ())
            found.append(tuple(info) if len(info) == 2 else ("Camera", ""))
    finally:
        for o in (enum, dev):
            if o:
                call(o, 2, ())
        if inited:
            ole.CoUninitialize()
    return found


# ------------------------------------------------------------ image functions
def orient(img, k, flip):
    k %= 4
    if k:
        img = cv2.rotate(img, (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE)[k - 1])
    return cv2.flip(img, 1) if flip else img


def build_lut(p):
    x = np.arange(256) / 255.0
    lut = np.empty((1, 256, 3), np.uint8)
    for c in range(3):
        y = (x * p["wb"][c] - 0.5) * p["contrast"] + 0.5 + p["brightness"]
        lut[0, :, c] = np.round(np.clip(y, 0, 1) ** (1 / p["gamma"]) * 255)
    return lut


def adjust(img, p):
    """Apply all image adjustments to a BGR image. Never changes the input."""
    if p["brightness"] or p["contrast"] != 1 or p["gamma"] != 1 or list(p["wb"]) != [1, 1, 1]:
        img = cv2.LUT(img, build_lut(p))
    if p["saturation"] != 1:
        s, w = p["saturation"], np.array([0.114, 0.587, 0.299])
        img = cv2.transform(img, np.eye(3) * s + np.tile(w, (3, 1)) * (1 - s))
    if p["clahe"] > 0:
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        L = cv2.createCLAHE(p["clahe"], (8, 8)).apply(cv2.extractChannel(lab, 0))
        cv2.insertChannel(L, lab, 0)
        img = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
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
    if p["peaking"]:
        g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        edge = cv2.convertScaleAbs(cv2.Laplacian(g, cv2.CV_16S, ksize=3))
        img = img.copy()
        img[edge > p["peak_level"]] = (40, 40, 255)
    return img


def compare(img, ref, mode, pos):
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
        return cv2.convertScaleAbs(cv2.absdiff(img, ref), alpha=1 + 4 * pos)
    return ref if int(time.time() * 2) % 2 else img


def focus_score(img):
    h, w = img.shape[:2]
    g = cv2.cvtColor(img[h // 4:h * 3 // 4, w // 4:w * 3 // 4], cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(g, cv2.CV_16S).std()) ** 2


def white_balance(img, xy=None):
    """Channel gains that make the picked spot (or the whole image) neutral."""
    if xy:
        x, y = map(int, xy)
        img = img[max(0, y - 8):y + 9, max(0, x - 8):x + 9]
    m = np.maximum(img.reshape(-1, 3).mean(0), 1.0)
    return [round(float(v), 3) for v in np.clip(m.mean() / m, 0.3, 3.0)]


def focus_stack(frames):
    """Merge frames taken at different focus heights into one all-sharp image."""
    h, w = frames[0].shape[:2]
    f = 480 / w

    def small(im):
        return cv2.cvtColor(cv2.resize(im, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)

    base_i = len(frames) // 2
    base = small(frames[base_i])
    best, out = None, None
    for i, im in enumerate(frames):
        if i != base_i:                   # refocusing shifts and scales the view slightly
            try:
                m = np.eye(2, 3, dtype=np.float32)
                _, m = cv2.findTransformECC(base, small(im), m, cv2.MOTION_AFFINE, (3, 60, 1e-5), None, 15)
                m[:, 2] /= f
                im = cv2.warpAffine(im, m, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                    borderMode=cv2.BORDER_REPLICATE)
            except cv2.error:
                pass
        g = cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        e = cv2.GaussianBlur(np.abs(cv2.Laplacian(g, cv2.CV_32F)), (0, 0), 5)
        if best is None:
            best, out = e, im.copy()
        else:
            mask = e > best
            out[mask], best[mask] = im[mask], e[mask]
    return out


# ------------------------------------------------------------ measuring
def parse_length(text):
    """'2.5', '1/8' or '1 1/2' -> float; raises ValueError when not positive."""
    try:
        v = float(sum(Fraction(t) for t in text.replace(",", ".").split()))
    except ZeroDivisionError:
        raise ValueError(text) from None
    if not v > 0:
        raise ValueError(text)
    return v


def nice_step(target):
    e = 10 ** math.floor(math.log10(target))
    return max((m * e for m in (1, 2, 5) if m * e <= target * 1.0001), default=e)


def fmt_len(px, mmpp, unit):
    return f"{px:.0f} px" if not mmpp else f"{px * mmpp / UNITS[unit]:.4g} {unit}"


def fmt_area(px2, mmpp, unit):
    return f"{px2:.0f} px²" if not mmpp else f"{px2 * (mmpp / UNITS[unit]) ** 2:.4g} {unit}²"


def primitives(a, mmpp, unit):
    """Shapes for one annotation, in image pixels; shared by screen and saved files."""
    t, pts = a["type"], a["pts"]
    p0, p1 = pts[0], pts[-1]
    mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    d = math.dist(p0, p1)
    if t == "Distance":
        return [("line", [p0, p1]), ("cap", p0, p1), ("cap", p1, p0), ("text", mid, fmt_len(d, mmpp, unit))]
    if t == "Rectangle":
        w, h = abs(p1[0] - p0[0]), abs(p1[1] - p0[1])
        label = f"{fmt_len(w, mmpp, unit)} × {fmt_len(h, mmpp, unit)}\n{fmt_area(w * h, mmpp, unit)}"
        return [("line", [p0, (p1[0], p0[1]), p1, (p0[0], p1[1]), p0]), ("text", mid, label)]
    if t == "Circle":
        return [("circle", p0, d), ("line", [p0, p1]),
                ("text", p0, f"Ø {fmt_len(2 * d, mmpp, unit)}\n{fmt_area(math.pi * d * d, mmpp, unit)}")]
    if t == "Angle":
        out = [("line", list(pts))]
        if len(pts) == 3 and math.dist(pts[0], pts[1]) and math.dist(pts[1], pts[2]):
            u, v = (math.atan2(q[1] - pts[1][1], q[0] - pts[1][0]) for q in (pts[0], pts[2]))
            deg = abs(math.degrees(u - v)) % 360
            out.append(("text", pts[1], f"{min(deg, 360 - deg):.1f}°"))
        return out
    if t == "Area":
        out = [("line", list(pts) + [p0])]
        if len(pts) > 2:
            nxt = list(pts[1:]) + [p0]
            area = abs(sum(a_[0] * b[1] - b[0] * a_[1] for a_, b in zip(pts, nxt))) / 2
            per = sum(math.dist(a_, b) for a_, b in zip(pts, nxt))
            c = (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))
            out.append(("text", c, f"{fmt_area(area, mmpp, unit)}\nperimeter {fmt_len(per, mmpp, unit)}"))
        return out
    if t == "Arrow":
        return [("arrow", p0, p1), ("text", p0, a.get("text", ""))]
    return [("text", p0, a.get("text", ""))]


def guides(region, size, mmpp, unit, show):
    """Crosshair, grid and scale bar. region = visible part of the image."""
    x0, y0, x1, y1 = region
    w, h = size
    out = []
    if show.get("grid"):
        step = nice_step(w / 8 * mmpp / UNITS[unit]) * UNITS[unit] / mmpp if mmpp else 100
        for n, length, line in ((w, h, 0), (h, w, 1)):
            v = n / 2 % step
            while v < n:
                out.append(("grid", [(v, 0), (v, length)] if not line else [(0, v), (length, v)]))
                v += step
    if show.get("cross"):
        out += [("line", [(w / 2, 0), (w / 2, h)]), ("line", [(0, h / 2), (w, h / 2)])]
    if show.get("bar") and mmpp:
        val = nice_step((x1 - x0) * 0.25 * mmpp / UNITS[unit])
        px = val * UNITS[unit] / mmpp
        bx, by = x0 + (x1 - x0) * 0.03, y1 - (y1 - y0) * 0.04
        out += [("bar", [(bx, by), (bx + px, by)]), ("text", (bx + px / 2, by - (y1 - y0) * 0.035), f"{val:g} {unit}")]
    return out


def arrow_head(a, b, size):
    ang = math.atan2(a[1] - b[1], a[0] - b[0])
    return [(b[0] + size * math.cos(ang + s), b[1] + size * math.sin(ang + s)) for s in (0.45, -0.45)]


def cap_ends(a, b, size):
    d = math.dist(a, b) or 1
    nx, ny = -(b[1] - a[1]) / d * size, (b[0] - a[0]) / d * size
    return [(a[0] - nx, a[1] - ny), (a[0] + nx, a[1] + ny)]


def render_overlay(size, items):
    """items = [(colour, primitives)] -> (BGR layer, mask), or None when empty."""
    if not items:
        return None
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
                l, r = arrow_head(pr[1], pr[2], lw * 9)
                d.line([pr[1], pr[2]], fill=col, width=lw)
                d.polygon([pr[2], l, r], fill=col)
            else:
                d.line(pr[1], fill="#5f7f8f" if k == "grid" else col,
                       width={"grid": 1, "bar": lw * 3}.get(k, lw))
    for col, (_, pos, txt) in texts:      # labels last so lines never cross them
        box = d.multiline_textbbox(pos, txt, font=font, anchor="mm", align="center")
        d.rectangle((box[0] - 5, box[1] - 3, box[2] + 5, box[3] + 3), fill=(16, 20, 24, 255))
        d.multiline_text(pos, txt, font=font, fill=col, anchor="mm", align="center")
    arr = np.array(im)
    return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR), (arr[:, :, 3] > 100).astype(np.uint8) * 255


def burn(img, overlay):
    if overlay is None or overlay[0].shape != img.shape:
        return img
    out = img.copy()
    cv2.copyTo(overlay[0], overlay[1], out)
    return out


# ------------------------------------------------------------ files
def save_image(path, bgr, meta):
    im, text = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), json.dumps(meta)
    if str(path).lower().endswith(".png"):
        info = PngInfo()
        info.add_text("microscope", text)
        im.save(path, pnginfo=info, compress_level=3)
    else:
        im.save(path, quality=95, subsampling=0, comment=text)


def load_image(path):
    with Image.open(path) as im:
        raw = im.info.get("microscope") or im.info.get("comment") or "{}"
        bgr = cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    try:
        meta = json.loads(raw)
        mmpp = float(meta.get("mm_per_px") or 0)
        meta = {"mm_per_px": mmpp if math.isfinite(mmpp) and mmpp > 0 else None}
    except (ValueError, TypeError, AttributeError):
        meta = {}
    return bgr, meta


def safe_name(s):
    return re.sub(r"[^\w\-]+", "_", s).strip("_")[:50]


# ------------------------------------------------------------ worker threads
class Camera(threading.Thread):
    """Owns the capture device; reconnects by itself after unplugging or a mode change."""

    def __init__(self, device=AUTO, res=RESOLUTIONS[0]):
        super().__init__(daemon=True)
        self.device, self.res, self.gen = device, res, 0
        self.frame, self.seq, self.fps = None, 0, 0.0
        self.connected, self.status, self.names = False, "Starting…", []
        self.quit = threading.Event()

    def configure(self, device, res):
        self.device, self.res = device, res
        self.gen += 1

    def _find(self):
        cams = list_cameras()
        self.names = [n for n, _ in cams]
        for i, (name, path) in enumerate(cams):
            if (MICROSCOPE_ID in path.lower()) if self.device == AUTO else name == self.device:
                return i
        return None

    def run(self):
        while not self.quit.is_set():
            try:
                self._session()
            except Exception:
                log.exception("camera")
                self.status = "Camera error, retrying (details in microscope.log)"
            self.connected = False
            self.quit.wait(1.5)

    def _session(self):
        gen, idx = self.gen, self._find()
        if idx is None:
            self.status = "Microscope not found: plug it in and choose PC Camera on its screen"
            return
        self.status = "Connecting…"
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        try:
            if not cap.isOpened():
                self.status = "Can't open the camera: is another program using it?"
                return
            w, h = map(int, self.res.split("x"))
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            good = changed = time.time()
            t0, n, prev = good, 0, None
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
                probe = f[::40, ::40]
                if prev is None or not np.array_equal(probe, prev):
                    changed, prev = now, probe.copy()
                elif now - changed > 8:   # a live sensor always has some noise
                    self.status = "Picture stuck, reconnecting…"
                    return
                if not self.connected and probe.mean() < 3 and now - t0 < 6:
                    self.status = "Warming up…"
                    continue
                self.frame, self.seq, self.connected = f, self.seq + 1, True
                n += 1
                if now - t0 >= 1:
                    self.fps, t0, n = n / (now - t0), now, 0
                self.status = f"Live {f.shape[1]}×{f.shape[0]}  {self.fps:.0f} fps"
        finally:
            cap.release()


class Engine(threading.Thread):
    """Turns raw frames into the displayed picture, and records video."""

    def __init__(self, camera, on_error):
        super().__init__(daemon=True)
        self.cam, self.on_error = camera, on_error
        self.adj = dict(DEFAULT_ADJ)      # replaced, never modified, by the UI thread
        self.orient = (0, False)
        self.still = None                 # frozen frame or opened picture
        self.still_adjust = True
        self.cmp_mode, self.cmp_pos, self.ref = "Off", 0.5, None
        self.version = 0
        self.out = self.plain = self.oriented = None
        self.out_seq, self.focus, self.hist = 0, 0.0, None
        self.overlay = None
        self.rec_lock, self.writer = threading.Lock(), None
        self.quit = threading.Event()

    def touch(self):
        self.version += 1

    def run(self):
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
                    new = last is None or key[:2] != last[:2]
                    last = key
                    p = self.adj
                    if still is None and p["denoise"] > 0:
                        if avg is None or avg.shape != raw.shape:
                            avg = raw.astype(np.float32)
                        elif new:
                            cv2.accumulateWeighted(raw, avg, 1 - p["denoise"])
                        raw = cv2.convertScaleAbs(avg)
                    elif still is None:
                        avg = None
                    img = orient(raw, *self.orient)
                    self.oriented = img
                    self.plain = adjust(img, p) if still is None or self.still_adjust else img
                    self.focus = focus_score(img)
                    self.hist = [cv2.calcHist([self.plain[::4, ::4]], [c], None, [64], [0, 256]).ravel()
                                 for c in range(3)]
                    self.out = compare(self.plain, self.ref, self.cmp_mode, self.cmp_pos)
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
        with self.rec_lock:
            if self.out is None:
                raise RuntimeError("No picture to record yet.")
            h, w = self.out.shape[:2]
            wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), REC_FPS, (w, h))
            if not wr.isOpened():
                raise RuntimeError("Could not create the video file.")
            self.rec_size, self.rec_t0, self.rec_n, self.writer = (w, h), time.time(), 0, wr

    def _record(self):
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
        with self.rec_lock:
            if self.writer is not None:
                self.writer.release()
                self.writer = None


# ------------------------------------------------------------ user interface
BG, PANEL, FG, DIM, ACC = "#12171b", "#1c2329", "#dfe7ec", "#8b9aa5", "#35c2a1"
TOOLS = ["Pan", "Distance", "Rectangle", "Circle", "Angle", "Area", "Arrow", "Note"]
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
  Calibration only holds for the same zoom, focus height and
  resolution, so save one per setup you use."""


class App:
    def __init__(self, root, camera=None):
        self.root = root
        self.cfg = self.load_settings()
        self.uiq = queue.Queue()
        self.io = ThreadPoolExecutor(1)
        self.cam = camera or Camera(self.cfg["device"], self.cfg["res"])
        self.eng = Engine(self.cam, lambda m: self.uiq.put(lambda: self.say(m, True)))
        self.eng.adj = dict(self.cfg["adj"])
        self.eng.orient = tuple(self.cfg["orient"])
        self.marks, self.live_marks = [], []
        self.draft = self.review = None
        self.review_mmpp = None
        self.scale, self.ox, self.oy, self.fit = 1.0, 0.0, 0.0, True
        self.shown_seq, self.dirty, self.photo = -1, True, None
        self.pan_from, self.cursor = None, None
        self.special = None               # "calibrate" / "white" one-shot tools
        self.focus_peak = 1.0
        self.lapse = self.stack = None
        self.timer_left, self.rec_path = 0, None
        self.msg_until, self.closing, self.is_full = 0, False, False
        self.thumbs = []
        self.helper = Help(self, types.SimpleNamespace(**globals()))
        self.build()
        self.cam.start()
        self.eng.start()
        self.refresh_gallery()
        self.tick()
        if not self.cfg["toured"]:
            root.after(1500, self.helper.start)

    # ---- settings
    def load_settings(self):
        cfg = dict(device=AUTO, res=RESOLUTIONS[0], adj=dict(DEFAULT_ADJ), orient=[0, False], unit="mm",
                   cals={}, cal="", folder=str(APP_DIR / "captures"), fmt="png", burn=True, clean=False,
                   show=dict(grid=False, cross=False, bar=True), color="#ffd23f", geometry="1360x860",
                   tips=True, toured=False)
        try:
            saved = json.loads(SETTINGS_FILE.read_text("utf-8"))
            for k, v in saved.items():
                if k in cfg and type(v) is type(cfg[k]):
                    if k in ("adj", "show"):
                        cfg[k].update({a: b for a, b in v.items() if a in cfg[k]})
                    else:
                        cfg[k] = v
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            log.exception("settings unreadable, using defaults")
        return cfg

    def save_settings(self):
        self.cfg["geometry"] = self.root.geometry() if self.root.state() == "normal" else self.cfg["geometry"]
        self.cfg["adj"] = self.eng.adj
        if self.review is None:
            self.cfg["orient"] = list(self.eng.orient)
        else:
            self.cfg["orient"] = list(self.live_orient)
        try:
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cfg, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, SETTINGS_FILE)
        except OSError:
            log.exception("could not save settings")

    # ---- layout
    def build(self):
        r = self.root
        r.title("Micro View")
        r.geometry(self.cfg["geometry"])
        r.minsize(980, 640)
        r.configure(bg=BG)
        st = ttk.Style(r)
        st.theme_use("clam")
        st.configure(".", background=PANEL, foreground=FG, fieldbackground="#0d1114", bordercolor="#2c363e",
                     lightcolor=PANEL, darkcolor=PANEL, troughcolor="#0d1114", arrowcolor=FG,
                     insertcolor=FG, font=("Segoe UI", 9))
        st.configure("TButton", background="#29333b", padding=(9, 4), width=0)
        st.map("TButton", background=[("active", "#35424c"), ("disabled", PANEL)],
               foreground=[("disabled", "#5b6770")])
        st.configure("TScale", background="#4a5a66")
        st.map("TScale", background=[("active", ACC)])
        st.configure("Go.TButton", background="#1d7f69")
        st.map("Go.TButton", background=[("active", "#249a80")])
        st.configure("Rec.TButton", background="#b3363e")
        st.map("Rec.TButton", background=[("active", "#cc434c")])
        st.configure("Toolbutton", padding=(8, 5), background="#29333b")
        st.map("Toolbutton", background=[("selected", "#1d7f69"), ("active", "#35424c")])
        for w in ("TCheckbutton", "TCombobox"):
            st.map(w, background=[("active", PANEL)], fieldbackground=[("readonly", "#0d1114")],
                   foreground=[("readonly", FG)], indicatorcolor=[("selected", ACC)])
        st.configure("TNotebook.Tab", padding=(9, 5), background=BG, lightcolor=PANEL, bordercolor="#2c363e")
        st.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", ACC)])
        st.configure("Dim.TLabel", foreground=DIM)
        st.configure("Head.TLabel", foreground=ACC, font=("Segoe UI Semibold", 10))
        r.option_add("*TCombobox*Listbox.background", "#0d1114")
        r.option_add("*TCombobox*Listbox.foreground", FG)

        self.bar = ttk.Frame(r, padding=5)
        self.bar.pack(fill="x")
        self.button(self.bar, "Snapshot", self.snap, "Go.TButton").pack(side="left", padx=2)
        self.rec_btn = self.button(self.bar, "Record", self.toggle_rec)
        self.rec_btn.pack(side="left", padx=2)
        self.freeze_btn = self.button(self.bar, "Freeze", self.toggle_freeze)
        self.freeze_btn.pack(side="left", padx=2)
        for t, f in (("Open…", self.open_dialog), ("Fit", self.set_fit), ("1:1", lambda: self.zoom_to(1)),
                     ("Rotate", lambda: self.turn("R")), ("Mirror", lambda: self.turn("H")),
                     ("Flip", lambda: self.turn("V")), ("Full screen", self.fullscreen), ("Tour", self.helper.start), ("Help", self.helper.menu)):
            self.button(self.bar, t, f).pack(side="left", padx=2)
        c = self.check(self.bar, "Picture tips", self.helper.tips_on,
                       lambda: self.cfg.update(tips=self.helper.tips_on.get()))
        c.pack_configure(side="left", padx=(8, 0), anchor="center")
        ttk.Label(self.bar, text="Focus").pack(side="left", padx=(14, 4))
        self.focus_cv = tk.Canvas(self.bar, width=150, height=14, bg="#0d1114", highlightthickness=0)
        self.focus_cv.pack(side="left")
        self.helper.tip(self.focus_cv, "focus_meter")
        self.focus_cv.bind("<Button-1>", lambda e: setattr(self, "focus_peak", 1.0))

        self.status = ttk.Label(r, padding=(8, 4), anchor="w")
        self.status.pack(side="bottom", fill="x")
        self.gal = tk.Frame(r, bg=BG, height=84)
        self.gal.pack(side="bottom", fill="x")
        self.gal.pack_propagate(False)
        self.helper.tip(self.gal, "gallery")

        self.side = ttk.Notebook(r, width=330)
        self.side.pack(side="right", fill="y")
        self.cv = tk.Canvas(r, bg="#07090b", highlightthickness=0, cursor="crosshair")
        self.cv.pack(fill="both", expand=True)
        self.img_item = self.cv.create_image(0, 0, anchor="nw")
        for name, fn in (("Image", self.tab_image), ("Measure", self.tab_measure), ("Capture", self.tab_capture),
                         ("Inspect", self.tab_inspect), ("Compare", self.tab_compare)):
            f = ttk.Frame(self.side, padding=10)
            self.side.add(f, text=name)
            fn(f)

        c = self.cv
        c.bind("<Configure>", lambda e: self.mark_dirty())
        c.bind("<MouseWheel>", self.on_wheel)
        c.bind("<Button-1>", self.on_down)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_up)
        c.bind("<Double-Button-1>", self.on_double)
        c.bind("<Motion>", self.on_move)
        for b in (2, 3):
            c.bind(f"<Button-{b}>", self.pan_start)
            c.bind(f"<B{b}-Motion>", self.pan_move)
            c.bind(f"<ButtonRelease-{b}>", lambda e: setattr(self, "pan_from", None))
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
        b = ttk.Button(parent, text=text, command=cmd, style=style, takefocus=0)
        self.helper.tip(b, text)
        return b

    def check(self, parent, text, var, cmd=None):
        c = ttk.Checkbutton(parent, text=text, variable=var, command=cmd, takefocus=0)
        c.pack(anchor="w", pady=1)
        self.helper.tip(c, text)
        return c

    def head(self, parent, text):
        ttk.Label(parent, text=text, style="Head.TLabel").pack(anchor="w", pady=(10, 3))

    def combo(self, parent, var, values, cmd=None, tip="", **kw):
        c = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", takefocus=0, **kw)

        def picked(_):
            c.selection_clear()
            self.cv.focus_set()
            if cmd:
                cmd()
        c.bind("<<ComboboxSelected>>", picked)
        self.helper.tip(c, tip)
        return c

    def row(self, parent, *buttons):
        f = ttk.Frame(parent)
        f.pack(fill="x", pady=2)
        for t, cmd in buttons:
            self.button(f, t, cmd).pack(side="left", fill="x", expand=True, padx=1)
        return f

    def tab_image(self, f):
        self.sliders = {}
        for key, label, lo, hi in (("brightness", "Brightness", -0.5, 0.5), ("contrast", "Contrast", 0.3, 3),
                                   ("gamma", "Gamma", 0.3, 3), ("saturation", "Colour", 0, 3),
                                   ("sharpen", "Sharpen", 0, 3), ("clahe", "Local contrast", 0, 6),
                                   ("denoise", "Noise averaging", 0, 0.95)):
            self.slider(f, key, label, lo, hi)
        self.head(f, "White balance")
        self.row(f, ("Auto", self.auto_white), ("Pick white…", lambda: self.arm("white")),
                 ("Reset", lambda: self.set_adj("wb", [1.0, 1.0, 1.0])))
        self.head(f, "View")
        self.mode = tk.StringVar(value=self.eng.adj["mode"])
        self.combo(f, self.mode, MODES, lambda: self.set_adj("mode", self.mode.get()), "view_mode").pack(fill="x")
        self.peaking = tk.BooleanVar(value=self.eng.adj["peaking"])
        self.check(f, "Focus peaking (sharp edges in red)", self.peaking,
                   lambda: self.set_adj("peaking", self.peaking.get()))
        self.slider(f, "peak_level", "Peaking threshold", 5, 120)
        self.adj_opened = tk.BooleanVar(value=False)
        self.check(f, "Also adjust opened pictures", self.adj_opened, self.sync_still)
        self.row(f, ("Reset all adjustments", self.reset_adj))
        self.hist_cv = tk.Canvas(f, height=80, bg="#0d1114", highlightthickness=0)
        self.hist_cv.pack(fill="x", pady=(8, 0))
        self.helper.tip(self.hist_cv, "histogram")

    def slider(self, f, key, label, lo, hi):
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text=label).pack(side="left")
        val = ttk.Label(top, style="Dim.TLabel")
        val.pack(side="right")

        def moved(v):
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
        for col in ("#ffd23f", "#ff5d5d", "#4de1ff", "#7dff6b", "#ffffff"):
            b = tk.Radiobutton(cf, bg=col, activebackground=col, selectcolor=col, indicatoron=False, width=3,
                               value=col, variable=self.color, bd=3, takefocus=0)
            b.pack(side="left", padx=2)
            self.helper.tip(b, "colours")
        self.head(f, "Calibration")
        self.cal = tk.StringVar(value=self.cfg["cal"])
        self.cal_box = self.combo(f, self.cal, ["", *self.cfg["cals"]], self.mark_dirty, "cal_list")
        self.cal_box.pack(fill="x")
        self.row(f, ("Calibrate…", lambda: self.arm("calibrate")), ("Remove", self.remove_cal))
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
        self.head(f, "Camera")
        self.dev = tk.StringVar(value=self.cfg["device"])
        self.dev_box = self.combo(f, self.dev, [AUTO], self.reconfigure, "device")
        self.dev_box.configure(postcommand=lambda: self.dev_box.configure(
            values=[AUTO, *dict.fromkeys(self.cam.names)]))
        self.dev_box.pack(fill="x", pady=2)
        self.res = tk.StringVar(value=self.cfg["res"])
        self.combo(f, self.res, RESOLUTIONS, self.reconfigure, "resolution").pack(fill="x", pady=2)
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
        self.stack_btn = self.button(f, "Start focus stack", self.toggle_stack)
        self.stack_btn.pack(fill="x", pady=3)

    def tab_inspect(self, f):
        self.head(f, "Part")
        self.part = tk.StringVar()
        e = ttk.Entry(f, textvariable=self.part)
        e.pack(fill="x")
        self.helper.tip(e, "part")
        self.head(f, "Notes")
        self.note = tk.Text(f, height=5, bg="#0d1114", fg=FG, insertbackground=FG, relief="flat", wrap="word",
                            font=("Segoe UI", 9))
        self.note.pack(fill="x")
        self.helper.tip(self.note, "notes")
        ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left",
                  text="Each result saves a snapshot and adds a line to inspection_log.csv.").pack(anchor="w", pady=6)
        rf = ttk.Frame(f)
        rf.pack(fill="x")
        for t, s in (("PASS", "Go.TButton"), ("FAIL", "Rec.TButton"), ("CHECK", "TButton")):
            self.button(rf, t, lambda t=t: self.verdict(t), s).pack(side="left", fill="x", expand=True, padx=1)
        self.row(f, ("Create and open report", self.report))
        self.tally = ttk.Label(f, style="Dim.TLabel")
        self.tally.pack(anchor="w", pady=4)
        self.counts = {"PASS": 0, "FAIL": 0, "CHECK": 0}

    def tab_compare(self, f):
        ttk.Label(f, style="Dim.TLabel", wraplength=300, justify="left",
                  text="Compare a part with a known good one. Set the reference, swap the part, "
                       "line it up in Split or Blend view, then try Difference or Blink.").pack(anchor="w")
        self.row(f, ("Use current view", self.set_ref), ("Load…", self.load_ref), ("Clear", self.clear_ref))
        self.ref_lbl = ttk.Label(f, text="No reference set", style="Dim.TLabel")
        self.ref_lbl.pack(anchor="w", pady=3)
        self.cmp = tk.StringVar(value="Off")
        self.combo(f, self.cmp, COMPARE, self.sync_cmp, "compare_mode").pack(fill="x", pady=4)
        ttk.Label(f, text="Split position / blend / difference strength").pack(anchor="w")
        self.cmp_scale = ttk.Scale(f, from_=0, to=1, value=0.5, command=lambda v: self.sync_cmp(), takefocus=0)
        self.cmp_scale.pack(fill="x")
        self.helper.tip(self.cmp_scale, "compare_pos")

    # ---- small helpers
    def say(self, text, warn=False, secs=5):
        self.status.config(text=text, foreground="#ff8b7b" if warn else ACC)
        self.msg_until = time.time() + secs

    def mark_dirty(self):
        self.dirty = True

    def on_key(self, e, key, fn):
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
        """Run file work off the UI thread, then done(result) on it."""
        def job():
            try:
                res = work()
            except Exception as e:
                log.exception("background job")
                self.uiq.put(lambda e=e: self.say(f"Failed: {e}", True, 10))
            else:
                if done:
                    self.uiq.put(lambda: done(res))
        self.io.submit(job)

    def size(self):
        return (self.eng.out.shape[1], self.eng.out.shape[0]) if self.eng.out is not None else (0, 0)

    def mmpp(self):
        if self.review is not None:
            return self.review_mmpp
        c = self.cfg["cals"].get(self.cal.get())
        return c["mm_per_px"] if c and c["res"] == self.live_res() else None

    def live_res(self):
        f = self.eng.still if self.eng.still is not None else self.cam.frame
        return f"{f.shape[1]}x{f.shape[0]}" if f is not None else self.res.get()

    def mark_items(self, region=None):
        m, u, size = self.mmpp(), self.unit.get(), self.size()
        items = [(ACC, guides(region or (0, 0, *size), size, m, u, {k: v.get() for k, v in self.show.items()}))]
        return [i for i in items if i[1]] + [(a["color"], primitives(a, m, u)) for a in self.marks]

    # ---- adjustments
    def set_adj(self, key, val):
        self.eng.adj = {**self.eng.adj, key: val}
        self.eng.touch()

    def reset_adj(self):
        for k, s in self.sliders.items():
            s.set(DEFAULT_ADJ[k])
        self.mode.set("Normal")
        self.peaking.set(False)
        self.eng.adj = dict(DEFAULT_ADJ)
        self.eng.touch()

    def flip_peaking(self):
        self.peaking.set(not self.peaking.get())
        self.set_adj("peaking", self.peaking.get())

    def flip_show(self, k):
        self.show[k].set(not self.show[k].get())
        self.mark_dirty()

    def auto_white(self):
        if self.eng.oriented is not None:
            self.set_adj("wb", white_balance(self.eng.oriented))
            self.say("White balance set from the whole picture. If one colour dominates, use Pick white.")

    def sync_still(self):
        self.eng.still_adjust = self.review is None or self.adj_opened.get()
        self.eng.touch()

    def sync_cmp(self):
        self.eng.cmp_mode, self.eng.cmp_pos = self.cmp.get(), float(self.cmp_scale.get())
        self.eng.touch()
        ref = self.eng.ref
        if self.cmp.get() != "Off":
            if ref is None:
                self.say("Set a reference first", True)
            elif self.eng.plain is not None and ref.shape != self.eng.plain.shape:
                self.say("The reference has a different size or rotation from this picture", True)

    # ---- modes
    def toggle_freeze(self):
        if self.review is not None or self.eng.still is not None:
            return self.go_live()
        if self.cam.frame is None:
            return self.say("No picture yet", True)
        self.eng.still = self.cam.frame
        self.freeze_btn.config(text="Go live", style="Go.TButton")
        self.eng.touch()

    def go_live(self):
        self.cancel()
        if self.review is not None:
            self.review, self.marks, self.eng.orient = None, self.live_marks, self.live_orient
            self.fit = True
        self.eng.still = None
        self.sync_still()
        self.freeze_btn.config(text="Freeze", style="TButton")

    def open_dialog(self):
        p = filedialog.askopenfilename(initialdir=self.cfg["folder"],
                                       filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp")])
        if p:
            self.open_image(p)

    def open_image(self, path):
        try:
            img, meta = load_image(path)
        except Exception as e:
            return self.say(f"Can't open that picture: {e}", True)
        self.show_still(img, meta.get("mm_per_px"), Path(path).name)

    def show_still(self, img, mmpp, name):
        self.cancel()
        if self.review is None:
            self.live_marks, self.live_orient = self.marks, self.eng.orient
        self.review, self.review_mmpp, self.marks = name, mmpp, []
        self.eng.orient, self.eng.still = (0, False), img
        self.fit = True
        self.sync_still()
        self.freeze_btn.config(text="Go live", style="Go.TButton")

    def turn(self, op):
        """Rotate / mirror after the current orientation, taking the marks along."""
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

    def reconfigure(self):
        self.cfg["device"], self.cfg["res"] = self.dev.get(), self.res.get()
        self.cam.configure(self.dev.get(), self.res.get())
        self.fit = True

    # ---- view
    def to_img(self, x, y):
        return ((x - self.ox) / self.scale, (y - self.oy) / self.scale)

    def to_cv(self, p):
        return (p[0] * self.scale + self.ox, p[1] * self.scale + self.oy)

    def set_fit(self):
        self.fit = True
        self.mark_dirty()

    def zoom_to(self, s, at=None):
        x, y = at or (self.cv.winfo_width() / 2, self.cv.winfo_height() / 2)
        ix, iy = self.to_img(x, y)
        self.scale, self.fit = min(20.0, max(0.05, s)), False
        self.ox, self.oy = x - ix * self.scale, y - iy * self.scale
        self.mark_dirty()

    def zoom_by(self, f, at=None):
        self.zoom_to(self.scale * f, at)

    def on_wheel(self, e):
        self.zoom_by(1.2 if e.delta > 0 else 1 / 1.2, (e.x, e.y))

    def pan_start(self, e):
        self.pan_from = (e.x - self.ox, e.y - self.oy)

    def pan_move(self, e):
        if self.pan_from:
            self.ox, self.oy, self.fit = e.x - self.pan_from[0], e.y - self.pan_from[1], False
            self.mark_dirty()

    def render(self):
        img = self.eng.out
        if img is None:
            return
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        h, w = img.shape[:2]
        if cw < 10 or ch < 10:
            return
        if self.fit:
            self.scale = min(cw / w, ch / h)
            self.ox, self.oy = (cw - w * self.scale) / 2, (ch - h * self.scale) / 2
        s = self.scale
        x0, y0 = max(0, int(-self.ox / s)), max(0, int(-self.oy / s))
        x1, y1 = min(w, math.ceil((cw - self.ox) / s)), min(h, math.ceil((ch - self.oy) / s))
        self.cv.delete("ov")
        if x1 <= x0 or y1 <= y0:
            self.cv.itemconfig(self.img_item, state="hidden")
            return
        size = (max(1, round((x1 - x0) * s)), max(1, round((y1 - y0) * s)))
        interp = cv2.INTER_AREA if s < 1 else cv2.INTER_NEAREST if s >= 4 else cv2.INTER_LINEAR
        crop = cv2.cvtColor(cv2.resize(img[y0:y1, x0:x1], size, interpolation=interp), cv2.COLOR_BGR2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(crop))
        self.cv.itemconfig(self.img_item, image=self.photo, state="normal")
        self.cv.coords(self.img_item, self.ox + x0 * s, self.oy + y0 * s)
        items = self.mark_items((x0, y0, x1, y1))
        if self.draft and len(self.draft["pts"]) > 1:
            items.append((self.draft["color"], primitives(self.draft, self.mmpp(), self.unit.get())))
        for col, prims in items:
            for pr in prims:
                self.draw(col, pr)

    def draw(self, col, pr):
        k, cv, kw = pr[0], self.cv, dict(tags="ov")
        if k == "text":
            if pr[2]:
                t = cv.create_text(*self.to_cv(pr[1]), text=pr[2], fill=col, justify="center",
                                   font=("Segoe UI Semibold", 10), **kw)
                b = cv.bbox(t)
                cv.tag_lower(cv.create_rectangle(b[0] - 4, b[1] - 2, b[2] + 4, b[3] + 2, fill="#101418",
                                                 outline="", **kw), t)
        elif k == "circle":
            (x, y), r = self.to_cv(pr[1]), pr[2] * self.scale
            cv.create_oval(x - r, y - r, x + r, y + r, outline=col, width=2, **kw)
        elif k == "cap":
            a, b = self.to_cv(pr[1]), self.to_cv(pr[2])
            cv.create_line(*cap_ends(a, b, 7), fill=col, width=2, **kw)
        elif k == "arrow":
            cv.create_line(self.to_cv(pr[1]), self.to_cv(pr[2]), fill=col, width=2, arrow="last",
                           arrowshape=(14, 16, 6), **kw)
        else:
            cv.create_line(*[self.to_cv(p) for p in pr[1]], fill="#5f7f8f" if k == "grid" else col,
                           width={"grid": 1, "bar": 5}.get(k, 2), **kw)

    # ---- drawing with the mouse
    def arm(self, what):
        self.cancel()
        self.special = what
        self.say("Drag along something of known length, such as a ruler" if what == "calibrate"
                 else "Click something that should be white or grey", secs=30)

    def cancel(self):
        self.draft = self.special = None
        self.mark_dirty()

    def escape(self):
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
            if tool == "Angle" and len(self.draft["pts"]) == 4:
                self.draft["pts"].pop()
                self.add_mark(self.draft)
                self.draft = None
            return
        self.draft = {"type": tool, "pts": [p, p], "color": self.color.get()}

    def snap_point(self, e):
        p = self.to_img(e.x, e.y)
        if self.draft and e.state & 1 and self.draft["type"] in ("Distance", "Arrow", "Angle"):
            a = self.draft["pts"][-2]
            d, ang = math.dist(a, p), round(math.atan2(p[1] - a[1], p[0] - a[0]) / (math.pi / 4)) * math.pi / 4
            p = (a[0] + d * math.cos(ang), a[1] + d * math.sin(ang))
        return p

    def on_move(self, e):
        self.cursor = self.to_img(e.x, e.y)
        if self.draft:
            self.draft["pts"][-1] = self.snap_point(e)
            self.mark_dirty()

    def on_drag(self, e):
        if self.draft:
            self.on_move(e)
        else:
            self.pan_move(e)

    def on_up(self, e):
        self.pan_from = None
        d = self.draft
        if not d or d["type"] in ("Angle", "Area"):
            return
        d["pts"][-1] = self.snap_point(e)
        self.draft = None
        self.mark_dirty()
        if math.dist(*d["pts"]) * self.scale < 4:
            return
        if self.special == "calibrate":
            self.special = None
            return self.finish_cal(math.dist(*d["pts"]))
        if d["type"] == "Arrow":
            d["text"] = simpledialog.askstring("Arrow", "Label (optional):", parent=self.root) or ""
        self.add_mark(d)

    def on_double(self, e):
        """Tk sends quick second clicks here instead of to on_down."""
        if self.draft and self.draft["type"] == "Area" and \
                math.dist(self.to_cv(self.draft["pts"][-2]), (e.x, e.y)) < 6:
            self.finish_area()
        else:
            self.on_down(e)

    def finish_area(self):
        d = self.draft
        if d and d["type"] == "Area" and len(d["pts"]) >= 4:
            d["pts"].pop()                # last point only follows the mouse
            self.add_mark(d)
            self.draft = None

    def add_mark(self, a):
        self.marks.append(a)
        self.mark_dirty()

    def undo(self):
        if self.draft:
            self.draft = None
        elif self.marks:
            self.marks.pop()
        self.mark_dirty()

    def clear_marks(self):
        self.marks.clear()
        self.cancel()

    def copy_values(self):
        rows = [f"{a['type']}\t" + " ".join(p[2].replace("\n", ", ") for p in
                                            primitives(a, self.mmpp(), self.unit.get()) if p[0] == "text")
                for a in self.marks]
        if not rows:
            return self.say("Nothing measured yet", True)
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(rows))
        self.say(f"Copied {len(rows)} value(s)")

    def finish_cal(self, px):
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
            return self.say("Calibrated this picture")
        name = simpledialog.askstring("Calibrate", "Name for this setup (zoom and height):",
                                      initialvalue=self.cal.get() or "Default", parent=self.root)
        if name and name.strip():
            self.set_cal(name.strip(), mmpp)

    def set_cal(self, name, mmpp):
        self.cfg["cals"][name] = {"mm_per_px": mmpp, "res": self.live_res()}
        self.cal.set(name)
        self.cal_box.config(values=["", *self.cfg["cals"]])
        self.sync_cfg()
        self.save_settings()
        self.mark_dirty()
        self.say(f"Calibration '{name}' saved")

    def remove_cal(self):
        n = self.cal.get()
        if n and messagebox.askyesno("Remove calibration", f"Remove the calibration '{n}'?"):
            self.cfg["cals"].pop(n, None)
            self.cal.set("")
            self.cal_box.config(values=["", *self.cfg["cals"]])
            self.mark_dirty()

    # ---- saving
    def folder(self):
        p = Path(self.cfg["folder"])
        p.mkdir(parents=True, exist_ok=True)
        return p

    def snap(self, folder=None, stem=None, quiet=False, done=None):
        """Save the current picture; returns its path, or None when there is nothing to save."""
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

        def work():
            size = (img.shape[1], img.shape[0])
            save_image(path, burn(img, render_overlay(size, items)), meta)
            if clean:
                save_image(path.with_stem(path.stem + "_clean"), img, meta)

        def after(_):
            if not quiet:
                self.say(f"Saved {path.name}")
                self.refresh_gallery()
                self.cv.config(bg="#ffffff")
                self.root.after(60, lambda: self.cv.config(bg="#07090b"))
            if done:
                done()
        self.background(work, after)
        return path

    def timer_snap(self, left=3):
        if left == 3 and self.timer_left:
            return
        self.timer_left = left
        if left:
            self.say(f"Snapshot in {left}…")
            self.root.after(1000, lambda: self.timer_snap(left - 1))
        else:
            self.snap()

    def toggle_rec(self):
        if self.eng.writer is not None:
            self.eng.stop_rec()
            self.rec_btn.config(text="Record", style="TButton")
            return self.say(f"Saved {self.rec_path.name}")
        try:
            self.rec_path = self.folder() / datetime.now().strftime("%Y-%m-%d_%H-%M-%S_video.mp4")
            self.update_rec_overlay()
            self.eng.start_rec(self.rec_path)
        except (OSError, RuntimeError) as e:
            return self.say(str(e), True)
        self.rec_btn.config(text="Stop", style="Rec.TButton")

    def update_rec_overlay(self):
        items = self.mark_items() if self.burn_var.get() else []
        key = (self.size(), repr(items))
        if key != getattr(self, "ov_key", None):
            self.ov_key, self.eng.overlay = key, render_overlay(self.size(), items)

    def toggle_lapse(self):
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

    def step_lapse(self):
        L = self.lapse
        if time.time() < L["next"]:
            return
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
        L, self.lapse = self.lapse, None
        self.lap_btn.config(text="Start time-lapse", style="TButton")
        files = L["files"]
        if len(files) < 2:
            return

        def work():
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
        if self.stack is None:
            if self.eng.still is not None or not self.cam.connected:
                return self.say("Focus stacking needs the live picture", True)
            self.stack = dict(frames=[], next=0, orient=self.eng.orient)
            self.stack_btn.config(text="Finish focus stack", style="Rec.TButton")
            return
        st, self.stack = self.stack, None
        self.stack_btn.config(text="Start focus stack", style="TButton")
        frames = st["frames"]
        if len(frames) < 2:
            return self.say("Not enough pictures for a stack", True)
        adj, mmpp = {**self.eng.adj, "peaking": False}, self.mmpp()
        self.say(f"Merging {len(frames)} pictures…", secs=120)

        def done(img):
            self.show_still(img, mmpp, "Focus stack (not saved yet)")
            self.say("Focus stack ready. Press S to save it.", secs=10)
        self.background(lambda: adjust(orient(focus_stack(frames), *st["orient"]), adj), done)

    def step_stack(self):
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

    # ---- folder, gallery, inspections
    def pick_folder(self):
        d = filedialog.askdirectory(initialdir=self.cfg["folder"])
        if d:
            self.cfg["folder"] = d
            self.folder_lbl.config(text=d)
            self.refresh_gallery()

    def open_folder(self):
        try:
            os.startfile(self.folder())
        except OSError as e:
            self.say(str(e), True)

    def refresh_gallery(self):
        folder = Path(self.cfg["folder"])

        def work():
            files = [p for p in folder.glob("*") if p.suffix.lower() in (".png", ".jpg")] if folder.is_dir() else []
            out = []
            for p in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:16]:
                try:
                    with Image.open(p) as im:
                        im.thumbnail((124, 74))
                        out.append((p, im.convert("RGB")))
                except OSError:
                    log.warning("no thumbnail for %s", p.name)
            return out

        def show(items):
            for w in self.gal.winfo_children():
                w.destroy()
            self.thumbs = [ImageTk.PhotoImage(im) for _, im in items]
            if not items:
                tk.Label(self.gal, text="Snapshots appear here. Click one to open and measure it; "
                                        "right-click to find the file.", bg=BG, fg=DIM).pack(side="left", padx=10)
            for (p, _), ph in zip(items, self.thumbs):
                b = tk.Label(self.gal, image=ph, bg=BG, cursor="hand2")
                b.pack(side="left", padx=3, pady=4)
                self.helper.tip(b, "gallery", register=False)
                b.bind("<Button-1>", lambda e, p=p: self.open_image(p))
                b.bind("<Button-3>", lambda e, p=p: subprocess.Popen(f'explorer /select,"{p}"'))
        self.background(work, show)

    def verdict(self, result):
        part, note = self.part.get().strip(), self.note.get("1.0", "end").strip()
        if not part:
            return self.say("Type a part name first", True)
        when = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        def logged():
            path = Path(self.cfg["folder"]) / "inspection_log.csv"
            try:
                new = not path.exists()
                with open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as fh:
                    w = csv.writer(fh)
                    if new:
                        w.writerow(["time", "part", "result", "notes", "picture"])
                    w.writerow([when, part, result, note, img.name])
            except OSError as e:
                return messagebox.showerror("Inspection log", "The result was not logged. Close "
                                                              f"inspection_log.csv if it is open, then try again.\n\n{e}")
            self.counts[result] += 1
            self.tally.config(text="This session:  " + "   ".join(f"{k} {v}" for k, v in self.counts.items()))
            self.note.delete("1.0", "end")
            self.say(f"{part}: {result} logged")
        img = self.snap(done=logged)

    def report(self):
        folder = Path(self.cfg["folder"])
        try:
            path = self.write_report(folder)
        except FileNotFoundError:
            return self.say("No inspections logged yet", True)
        except (OSError, KeyError) as e:
            return self.say(f"Could not create the report: {e}", True, 10)
        os.startfile(path)

    @staticmethod
    def write_report(folder):
        with open(folder / "inspection_log.csv", newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        col = {"PASS": "#167a5f", "FAIL": "#b3262f"}
        cards = "".join(
            f'<article><a href="{urllib.parse.quote(r["picture"])}"><img src="{urllib.parse.quote(r["picture"])}" '
            f'loading="lazy" alt=""></a><h2>{html.escape(r["part"])}</h2>'
            f'<b style="color:{col.get(r["result"], "#8a6100")}">{html.escape(r["result"])}</b> '
            f'<small>{html.escape(r["time"])}</small><p>{html.escape(r["notes"])}</p></article>'
            for r in reversed(rows))
        n = {k: sum(r["result"] == k for r in rows) for k in ("PASS", "FAIL", "CHECK")}
        out = folder / "inspection_report.html"
        out.write_text(
            '<!doctype html><meta charset="utf-8"><title>Inspection report</title><style>'
            "body{font:15px Segoe UI,sans-serif;margin:32px;color:#1b2328}main{display:grid;gap:20px;"
            "grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}article{border:1px solid #cfd8dd;"
            "padding:12px;break-inside:avoid}img{width:100%}h2{font-size:17px;margin:8px 0 2px}"
            "p{white-space:pre-wrap}</style><h1>Inspection report</h1>"
            f"<p>{len(rows)} inspected: {n['PASS']} pass, {n['FAIL']} fail, {n['CHECK']} to check</p>"
            f"<main>{cards}</main>", "utf-8")
        return out

    # ---- compare
    def set_ref(self):
        if self.eng.plain is not None:
            self.eng.ref = self.eng.plain
            self.ref_lbl.config(text="Reference: captured " + datetime.now().strftime("%H:%M:%S"))
            if self.cmp.get() == "Off":
                self.cmp.set("Split")
            self.sync_cmp()

    def load_ref(self):
        p = filedialog.askopenfilename(initialdir=self.cfg["folder"], filetypes=[("Pictures", "*.png *.jpg *.jpeg")])
        if not p:
            return
        try:
            self.eng.ref = load_image(p)[0]
        except Exception as e:
            return self.say(f"Can't open that picture: {e}", True)
        self.ref_lbl.config(text=f"Reference: {Path(p).name}")
        self.sync_cmp()

    def clear_ref(self):
        self.cmp.set("Off")
        self.eng.ref = None
        self.ref_lbl.config(text="No reference set")
        self.sync_cmp()

    # ---- window
    def fullscreen(self):
        self.helper.end()
        self.is_full = not self.is_full
        self.root.attributes("-fullscreen", self.is_full)
        if self.is_full:
            for w in (self.bar, self.side, self.gal, self.status):
                w.pack_forget()
        else:
            self.cv.pack_forget()
            self.bar.pack(fill="x")
            self.status.pack(side="bottom", fill="x")
            self.gal.pack(side="bottom", fill="x")
            self.side.pack(side="right", fill="y")
            self.cv.pack(fill="both", expand=True)
        self.set_fit()

    def shortcuts(self):
        messagebox.showinfo("Micro View help", HELP)

    def tick(self):
        if self.closing:
            return
        try:
            while True:
                try:
                    self.uiq.get_nowait()()
                except queue.Empty:
                    break
            if self.lapse:
                self.step_lapse()
            if self.stack is not None:
                self.step_stack()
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
            self.say("Something went wrong (details in microscope.log)", True)
        self.root.after(15, self.tick)

    def slow_update(self):
        e = self.eng
        self.focus_peak = max(self.focus_peak * 0.998, e.focus, 1.0)
        frac = min(1.0, e.focus / self.focus_peak)
        self.focus_cv.delete("all")
        self.focus_cv.create_rectangle(0, 0, 150 * frac, 14, width=0,
                                       fill=ACC if frac > 0.85 else "#d9a441" if frac > 0.5 else "#b3363e")
        if e.hist and self.hist_cv.winfo_ismapped():
            self.hist_cv.delete("all")
            w, top = self.hist_cv.winfo_width(), max(float(h[1:-1].max()) for h in e.hist) or 1
            for h, col in zip(e.hist, ("#4b8dff", "#49c96d", "#ff6161")):
                self.hist_cv.create_line(*[c for i, v in enumerate(h) for c in
                                           (i * w / 63, 78 - 74 * min(1, float(v) / top))], fill=col)
        m = self.mmpp()
        c = self.cfg["cals"].get(self.cal.get())
        self.cal_info.config(text=(
            f"1 mm = {1 / m:.0f} px" if m else
            f"This calibration is for {c['res']}, so sizes show in pixels" if c and self.review is None else
            "Not calibrated: sizes show in pixels"))
        if self.eng.writer is not None:
            t = int(time.time() - self.eng.rec_t0)
            self.rec_btn.config(text=f"Stop {t // 60}:{t % 60:02d}")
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
        self.status.config(text=text, foreground=FG if good or e.still is not None else "#ff8b7b")

    def sync_cfg(self):
        self.cfg.update(unit=self.unit.get(), cal=self.cal.get(), fmt=self.fmt.get(), burn=self.burn_var.get(),
                        clean=self.clean_var.get(), color=self.color.get(),
                        show={k: v.get() for k, v in self.show.items()})

    def close(self):
        self.closing = True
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
        self.cam.join(4)
        self.root.destroy()


def main():
    handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=300_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s")
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()

    def failed(*exc):
        log.error("ui", exc_info=exc)
        messagebox.showerror("Micro View", f"{exc[1]}\n\nDetails are in microscope.log")
    root.report_callback_exception = failed
    try:
        App(root)
    except Exception as e:
        log.exception("startup")
        messagebox.showerror("Micro View", f"Could not start: {e}")
        sys.exit(1)
    root.mainloop()


if __name__ == "__main__":
    main()
