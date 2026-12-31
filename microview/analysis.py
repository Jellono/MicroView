"""Image analysis for Micro View: edges, objects, lens correction, codes, differences, reports.

Author: David Libby
Contributors: sakuramisakas-max (the outlines of find_objects, pull request 15)

Each function here takes pictures or numbers and returns pictures or numbers. None of
them knows about the window, so each one can be tested alone (see tests/test_analysis.py).
Pictures are numpy arrays in the BGR colour order of OpenCV.

Contents:
    snap_distance     move the ends of a measured line onto the nearest sharp edges
    find_objects      find the separate objects in a picture, for counting and sizing
    lens_maps, correct_points, estimate_lens
                      correct the bend of straight lines that a cheap lens makes
    height_picture    turn the frame numbers of a focus stack into a coloured height map
    read_code         read a QR code or a barcode
    difference, highlight
                      find where a part differs from the reference part
    pdf_report        write the inspection report as a PDF file
"""
import math
import re
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import align
from .pictures import open_picture
from .themes import REPORT_DIM, REPORT_EMPTY, REPORT_LINE, REPORT_PAGE, REPORT_TEXT, RESULTS


def grey(img):
    """Return img as a grey picture. A grey picture is returned as it is."""
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


# ------------------------------------------------------------ edge snap
def snap_distance(img, a, b, reach=14, width=7, min_step=12):
    """Move the two ends of a measured line onto the nearest sharp edges.

    img       the picture.
    a, b      the ends of the line, as (x, y) in image pixels.
    reach     how far an end can move along the line, in pixels, in each direction.
    width     the edge is searched in a band of this many pixels across the line, which
              makes the result steady on a noisy picture.
    min_step  the smallest change of brightness (0 to 255) that counts as an edge.

    Returns (a, b), each moved or as it was. An end moves only along the line, so the
    direction of the measurement does not change. An end with no clear edge in reach stays.

    How: for each end, read the brightness along the line from "reach" before the end to
    "reach" after it. The edge is where the brightness changes fastest. A parabola through
    the strongest change and its two neighbours gives the place to a part of a pixel.
    """
    g = grey(img).astype(np.float32)
    length = math.dist(a, b)
    if length < 2:
        return a, b
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    out = []
    # The second end must not cross the first, so its search stops at the middle of the line.
    for (px, py), limit in ((a, length / 2), (b, length / 2)):
        r = min(reach, max(2, int(limit)))
        t = np.arange(-r, r + 1, dtype=np.float32)
        profile = np.zeros(len(t), np.float32)
        for off in np.linspace(-(width - 1) / 2, (width - 1) / 2, width):
            xs = (px + ux * t - uy * off).astype(np.float32)[None]
            ys = (py + uy * t + ux * off).astype(np.float32)[None]
            profile += cv2.remap(g, xs, ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]
        profile /= width
        step = np.abs(np.convolve(profile, [1, 0, -1], "valid"))      # change over 2 pixels, at t[1:-1]
        i = int(step.argmax())
        if step[i] < min_step:
            out.append((px, py))
            continue
        shift = float(t[i + 1])
        if 0 < i < len(step) - 1:                                    # the parabola through three values
            before, here, after = step[i - 1], step[i], step[i + 1]
            if before + after - 2 * here:
                shift += 0.5 * float(before - after) / float(before + after - 2 * here)
        out.append((px + ux * shift, py + uy * shift))
    return out[0], out[1]


# ------------------------------------------------------------ count objects
def find_objects(img, min_area=40, max_count=300):
    """Find the separate objects in a picture: particles, holes, drops, solder balls.

    img        the picture.
    min_area   objects smaller than this many pixels are noise and are left out.
    max_count  at most this many objects are returned, the largest first.

    Returns (outlines, bright). "outlines" is a list of outlines, each a list of (x, y)
    corners in image pixels. "bright" is True when the objects are brighter than the
    background.

    How: the picture is split into dark and bright at the level that separates the two
    best (the Otsu method). The smaller of the two parts is taken as the objects, the
    larger as the background. Objects that touch each other count as one.
    """
    g = cv2.GaussianBlur(grey(img), (5, 5), 0)
    _, mask = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = cv2.countNonZero(mask) * 2 < mask.size
    if not bright:
        mask = cv2.bitwise_not(mask)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = sorted((c for c in found if cv2.contourArea(c) >= min_area), key=cv2.contourArea, reverse=True)
    outlines = [o for o in (_outline(c) for c in found[:max_count]) if o]
    return outlines, bright


# The outline of one object.
#
# The three ideas of this part come from sakuramisakas-max on GitHub, in pull request 15
# (https://github.com/Jellono/MicroView/pull/15), which corrected issue 6. Thank you.
#   1. The outline is made simpler by two pixels at most. Before, the permitted error was
#      1 % of the outline length, and a long, thin object became a line with no area.
#   2. The area of the simpler outline is checked against the area of the object. If the
#      two do not agree, a finer outline is used.
#   3. OpenCV traces an outline through the centres of the pixels at the border of the
#      object. The outline is moved out to the outer edges of those pixels, so that it
#      has the full area of the object.
# Built on these: the outline is moved out by the distance that gives it exactly the area
# of the object (_grow), and each corner moves along both of its sides (_offset).
def _outline(c):
    """Return the outline of one object as a list of (x, y) corners, or None.

    c  the contour of the object from cv2.findContours, traced through pixel centres.

    The outline has few corners, so the mark is light to draw. It is not more than two
    pixels from the border of the object, and its area is the pixel count of the object.
    """
    target = _pixel_count(c)
    limit = min(2.0, max(0.6, 0.01 * cv2.arcLength(c, True)))
    # From coarse to fine. The last step, 0, keeps each corner of the contour.
    for error in (limit, 0.95, 0.6, 0.0):
        if error > limit:
            continue
        corners = cv2.approxPolyDP(c, error, True) if error else c
        if len(corners) < 3:
            continue                                     # the two sides became one line
        outline = _grow(corners[:, 0].astype(np.float64), target, strict=error > 0)
        if outline is not None:
            return outline
    return None


def _pixel_count(c):
    """Return how many pixels are on and inside the contour c: the true area of the object.

    cv2.contourArea gives less, because the contour goes through the centres of the border
    pixels. Pick's theorem gives the count: area + border points / 2 + 1. Each piece of a
    contour is level, upright or at 45 degrees, so the number of its border points is the
    larger of its two steps.
    """
    pts = c[:, 0].astype(np.int64)
    steps = np.abs(np.roll(pts, -1, axis=0) - pts).max(axis=1)
    return cv2.contourArea(c) + steps.sum() / 2 + 1


def _polygon_area(pts):
    """Return the area of the polygon pts with its sign: positive or negative with the direction."""
    x, y = pts[:, 0], pts[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2


# The outline moves out by 0.5 pixels when it has each corner of the contour: from the
# pixel centres to the pixel edges. A simpler outline has lost some area, so it moves a
# little more or less. Outside these limits the simpler outline is too far from the object.
GROW_MIN, GROW_MAX = 0.25, 0.75


def _grow(pts, target, strict=True):
    """Move the polygon pts out until its area is target. Return the new corners, or None.

    pts     the corners as an array of (x, y).
    target  the wanted area.
    strict  True: return None when the distance is outside GROW_MIN to GROW_MAX.
            False: use the nearest permitted distance.
    """
    area = _polygon_area(pts)
    length = float(np.hypot(*(np.roll(pts, -1, axis=0) - pts).T).sum())
    if not area or not length:
        return None
    # The direction of the outline is not assumed. The sign of the area gives it.
    side = 1.0 if area > 0 else -1.0
    dist = (target - abs(area)) / length
    if strict and not GROW_MIN - 0.25 <= dist <= GROW_MAX + 0.25:
        return None                                       # far outside: do not spend time on it
    out = pts
    for _ in range(4):                                    # the corners add a little area: correct for it
        out = _offset(pts, dist, side)
        miss = target - abs(_polygon_area(out))
        if abs(miss) < 0.001 * target:
            break
        dist += miss / length
    if not GROW_MIN <= dist <= GROW_MAX:
        if strict:
            return None
        out = _offset(pts, min(GROW_MAX, max(GROW_MIN, dist)), side)
    return [(float(x), float(y)) for x, y in out]


def _offset(pts, dist, side):
    """Move each side of the polygon pts out by dist pixels and return the new corners.

    A corner moves along both of its sides, so a square corner moves by dist in x and in y.
    A very sharp corner would move far away, so its move is limited to about 3 x dist.
    side is +1 or -1: the sign of the area of the polygon.
    """
    before = pts - np.roll(pts, 1, axis=0)                # the side that comes to each corner
    after = np.roll(pts, -1, axis=0) - pts                # the side that leaves each corner

    def normal(v):
        """Return for each side the direction away from the polygon, one pixel long."""
        v = v / np.maximum(np.hypot(v[:, 0], v[:, 1]), 1e-9)[:, None]
        return np.stack([v[:, 1], -v[:, 0]], axis=1) * side
    n1, n2 = normal(before), normal(after)
    turn = np.maximum(1 + (n1 * n2).sum(axis=1), 0.2)[:, None]
    return pts + (n1 + n2) / turn * dist


# ------------------------------------------------------------ lens correction
# The model: a point at the distance r from the centre of the picture moves to the
# distance r * (1 + k * r * r). r is 1 at the corners of the picture. k is the one
# number that describes the lens: 0 for a perfect lens, positive when straight lines
# bend toward the centre (barrel shape), negative for the opposite (cushion shape).
def correct_points(pts, size, k):
    """Return the corrected places of points of the camera picture.

    pts   an array of (x, y) rows.
    size  (width, height) of the picture.
    k     the lens number.
    """
    w, h = size
    c = np.array([(w - 1) / 2, (h - 1) / 2], np.float32)
    v = (np.asarray(pts, np.float32) - c) / (math.hypot(w, h) / 2)
    return c + v * (1 + k * (v * v).sum(axis=1, keepdims=True)) * (math.hypot(w, h) / 2)


def lens_maps(size, k):
    """Return the two maps for cv2.remap that correct a camera picture of the given size.

    For each pixel of the corrected picture, the maps give the place in the camera picture
    to take the colour from. That is the model backwards, which has no formula. So the
    place is found by repeated steps; six steps are exact enough for any real lens.
    """
    w, h = size
    half = math.hypot(w, h) / 2
    ux = (np.arange(w, dtype=np.float32) - (w - 1) / 2) / half
    uy = (np.arange(h, dtype=np.float32) - (h - 1) / 2) / half
    ux, uy = np.meshgrid(ux, uy)
    vx, vy = ux.copy(), uy.copy()
    for _ in range(6):
        f = 1 + k * (vx * vx + vy * vy)
        vx, vy = ux / f, uy / f
    return vx * half + (w - 1) / 2, vy * half + (h - 1) / 2


def _lines(g):
    """Return the long edge lines of a grey picture, each as an array of (x, y) points.

    Edge points are split into "nearly upright" and "nearly level" by the direction of the
    brightness change. Inside one group, the points that touch form one line. Crossing
    lines of a grid belong to different groups, so they do not join. Where two lines
    cross, each one has a gap. The gap is closed along the direction of the line, over
    15 % of the picture, so the pieces of one printed line count as one line.
    """
    g = cv2.GaussianBlur(g, (5, 5), 0)
    edges = cv2.Canny(g, 40, 110)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    h, w = g.shape
    lines = []
    tall, wide = np.ones((int(0.15 * h) | 1, 3), np.uint8), np.ones((3, int(0.15 * w) | 1), np.uint8)
    # A printed line has two edges: dark to bright on one side, bright to dark on the other.
    # The sign of the brightness change keeps the two apart, so each edge is a line of its own.
    for mask, kernel, along in (((edges > 0) & (gx > 2 * np.abs(gy)), tall, 1),
                                ((edges > 0) & (-gx > 2 * np.abs(gy)), tall, 1),
                                ((edges > 0) & (gy > 2 * np.abs(gx)), wide, 0),
                                ((edges > 0) & (-gy > 2 * np.abs(gx)), wide, 0)):
        joined = cv2.dilate(mask.astype(np.uint8), kernel)           # close the small gaps at crossings
        n, labels, stats, _ = cv2.connectedComponentsWithStats(joined)
        labels[~mask] = 0                                            # keep only real edge points
        for i in range(1, n):
            length = stats[i, cv2.CC_STAT_HEIGHT if along else cv2.CC_STAT_WIDTH]
            across = stats[i, cv2.CC_STAT_WIDTH if along else cv2.CC_STAT_HEIGHT]
            if length < 0.3 * (h if along else w) or across > 0.12 * length + 12:
                continue
            ys, xs = np.nonzero(labels == i)
            if len(xs) >= 40:
                step = max(1, len(xs) // 400)
                lines.append(np.column_stack([xs, ys])[::step].astype(np.float32))
    return lines


def _bend(lines, size, k):
    """Return how far the lines are from straight after correction with k: the mean distance in pixels."""
    total = 0.0
    for pts in lines:
        p = correct_points(pts, size, k)
        p = p - p.mean(axis=0)
        # The smallest singular value is the spread of the points across their best straight line.
        total += float(np.linalg.svd(p, compute_uv=False)[-1]) / math.sqrt(len(p))
    return total / len(lines)


def estimate_lens(img):
    """Find the lens number k from a picture of straight lines, such as the printed calibration grid.

    Returns (k, lines, before, after): the lens number, how many long lines were used, and
    how far the lines were from straight before and after the correction, in pixels.
    Returns None when the picture has fewer than 4 long lines.

    How: lines that are straight on the paper must be straight in the picture. The function
    tries many values of k and keeps the one that makes the lines straightest.
    """
    g = grey(img)
    full = g.shape[1]
    if full > 960:                                # a smaller copy is faster and gives the same lens number
        g = cv2.resize(g, (960, round(960 * g.shape[0] / full)), interpolation=cv2.INTER_AREA)
    size, scale = g.shape[1::-1], full / g.shape[1]
    lines = _lines(g)
    if len(lines) < 4:
        return None
    ks = np.linspace(-0.4, 0.4, 41)
    costs = [_bend(lines, size, k) for k in ks]
    best = float(ks[int(np.argmin(costs))])
    for width in (0.02, 0.004, 0.0008):                              # look closer around the best value, three times
        ks = np.linspace(best - width, best + width, 11)
        costs = [_bend(lines, size, k) for k in ks]
        best = float(ks[int(np.argmin(costs))])
    return round(best, 4), len(lines), _bend(lines, size, 0.0) * scale, _bend(lines, size, best) * scale


# ------------------------------------------------------------ height map
def height_picture(depth, count):
    """Turn the frame numbers of a focus stack into a coloured height map.

    depth  for each pixel, the number of the frame that was sharpest there (see focus_stack).
           The user turns the focus from the bottom of the part to the top, so a higher
           number means a higher place on the part.
    count  how many frames the stack has.

    Returns a BGR picture: blue is low, red is high. The numbers are smoothed first, because
    single pixels jump between frames where the part has little detail.
    """
    d = cv2.medianBlur(depth.astype(np.uint8), 9)
    d = cv2.GaussianBlur(d.astype(np.float32), (0, 0), 6)
    d = np.clip(d * (255.0 / max(1, count - 1)), 0, 255).astype(np.uint8)
    return cv2.applyColorMap(d, cv2.COLORMAP_TURBO)


# ------------------------------------------------------------ codes
def read_code(img):
    """Read a QR code or a barcode in the picture. Return its text, or "" when none is found.

    The QR reader goes first. The barcode reader reads the common product and industry
    codes (EAN, UPC, Code 128, Code 39 and others). An OpenCV build without a barcode
    reader gives QR codes only.
    """
    try:
        text = cv2.QRCodeDetector().detectAndDecode(img)[0]
    except cv2.error:
        text = ""
    if text:
        return text
    try:
        found = cv2.barcode.BarcodeDetector().detectAndDecode(img)
    except (cv2.error, AttributeError):
        return ""
    # Different OpenCV versions return the texts in a different place of the result.
    for part in found:
        if isinstance(part, str) and part:
            return part
        if isinstance(part, (list, tuple)) and part and isinstance(part[0], str) and part[0]:
            return part[0]
    return ""


# ------------------------------------------------------------ difference to the reference
def difference(img, ref, level=30, valid=None, w=320):
    """Compare a part with the reference part.

    img, ref  two pictures of one size.
    level     how much the brightness must differ (0 to 255) to count.
    valid     a mask of the same size, 255 where img shows the part. After the two pictures are
              lined up, a strip at the edges is only in one of them, and it must not count.
    w         the width of the mask. A larger one sees smaller parts.

    Returns (percent, mask): the part of the picture that differs, in percent, and a small
    mask (w pixels wide, 255 where the pictures differ). Small differences from noise and
    from a position that is off by a pixel are removed first.
    """
    h = max(8, round(w * img.shape[0] / img.shape[1]))
    mask = differs(*small_pair(img, ref, w, h), level)
    if valid is None:
        return 100.0 * cv2.countNonZero(mask) / mask.size, mask
    seen = small_valid(valid, w, h)
    mask &= seen
    return 100.0 * cv2.countNonZero(mask) / max(1, cv2.countNonZero(seen)), mask


def small_pair(img, ref, w, h):
    """Return both pictures as small grey copies with little noise."""
    return [cv2.GaussianBlur(cv2.resize(grey(p), (w, h), interpolation=cv2.INTER_AREA), (5, 5), 0) for p in (img, ref)]


def differs(a, b, level=30):
    """Return a mask: 255 where two small grey pictures differ. Single pixels do not count."""
    mask = (cv2.absdiff(a, b) > level).astype(np.uint8) * 255
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def small_valid(valid, w, h):
    """Return the mask "valid" in the size of a difference mask, without the blurred strip at its edge."""
    seen = (cv2.resize(valid, (w, h), interpolation=cv2.INTER_AREA) == 255).astype(np.uint8) * 255
    return cv2.erode(seen, np.ones((7, 7), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=255)


class AreaResult(NamedTuple):
    """The result of one area.

        pct    how much of the area differs, in percent, or None when there is no result.
        alarm  True when pct is above the limit.
        why    the reason when there is no result: "not in view" or "not checked".
        place  a 2x3 matrix: the place of the area in the picture that is lined up as a whole.
               None means the same place.
    """
    pct: float | None
    alarm: bool
    why: str = ""
    place: np.ndarray | None = None


SURE_AREA = 0.45                          # the lowest correlation of the surroundings that counts


def check_areas(img, ref, areas, valid=None):
    """Compare only the marked areas of a part with the reference part.

    areas  a list of dicts with "box" (x0, y0, x1, y1) in pixels of the reference, and "limit",
           the largest difference in percent that is still good.

    Returns an AreaResult for each area.
    A small part is a large share of its own area. So this finds a missing part that is too
    small for the difference of the full picture.

    An area above its limit gets a second look: align.local() lines it up by itself, because a
    part that is higher than its base is at a different place after a move. The alarm stays
    only when no place near it fits. When the surroundings do not fit either, for example
    because a hand is in the picture, the app cannot tell, and the area is "not checked".
    """
    if not areas:
        return []
    w, h = 640, max(8, round(640 * img.shape[0] / img.shape[1]))
    a, b = small_pair(img, ref, w, h)
    mask = differs(a, b)
    seen = np.full((h, w), 255, np.uint8) if valid is None else small_valid(valid, w, h)
    sx, sy = w / ref.shape[1], h / ref.shape[0]
    out = []
    for area in areas:
        x0, y0, x1, y1 = area["box"]
        x0, y0 = max(0, int(x0 * sx)), max(0, int(y0 * sy))
        x1, y1 = min(w, max(x0 + 1, math.ceil(x1 * sx))), min(h, max(y0 + 1, math.ceil(y1 * sy)))

        def share(mask, seen, x=0, y=0):
            """Return the percent of the area that differs. x, y is the corner of the masks. None: not in view."""
            part = np.s_[y0 - y:y1 - y, x0 - x:x1 - x]
            view = cv2.countNonZero(seen[part])
            if view < (x1 - x0) * (y1 - y0) / 2:
                return None
            return 100.0 * cv2.countNonZero(mask[part] & seen[part]) / view
        pct = share(mask, seen) if x1 > x0 and y1 > y0 else None
        if pct is None:
            out.append(AreaResult(None, False, "not in view"))
            continue
        place, surroundings = None, None
        if pct > area["limit"]:
            for own in (False, True):
                m, score = align.local(a, b, (x0, y0, x1, y1), seen, own)
                if m is None:
                    continue
                if not own:
                    surroundings = score
                # Only the pixels around the area are necessary: it keeps the check fast.
                x, y, right, low = max(0, x0 - 6), max(0, y0 - 6), min(w, x1 + 6), min(h, y1 + 6)
                cut = np.column_stack([m[:, :2], m[:, :2] @ [x, y] + m[:, 2]])
                near, sees = (cv2.warpAffine(p, cut, (right - x, low - y), flags=how | cv2.WARP_INVERSE_MAP)
                              for p, how in ((a, cv2.INTER_LINEAR), (seen, cv2.INTER_NEAREST)))
                new = share(differs(near, b[y:low, x:right]), sees, x, y)
                if new is not None and new < pct:
                    pct, place = new, align.full_size(m, 1 / sx)
                if pct <= area["limit"]:
                    break
        alarm = pct > area["limit"]
        if alarm and surroundings is not None and surroundings < SURE_AREA:
            out.append(AreaResult(None, False, "not checked"))
        else:
            out.append(AreaResult(pct, alarm, "", place))
    return out


def highlight(img, ref, level=30, valid=None):
    """Return img with the areas that differ from ref marked in red, with a red outline. valid: see difference()."""
    _, mask = difference(img, ref, level, valid)
    mask = cv2.resize(mask, img.shape[1::-1], interpolation=cv2.INTER_NEAREST)
    out = img.copy()
    red = np.zeros_like(img)
    red[:] = (40, 40, 255)
    hit = mask > 0
    out[hit] = cv2.addWeighted(img, 0.45, red, 0.55, 0)[hit]
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(out, found, -1, (40, 40, 255), max(2, img.shape[1] // 600))
    return out


# ------------------------------------------------------------ PDF report
def _font(size, bold=False):
    """Return a font of the given size: Segoe UI on Windows, DejaVu on Linux, else the Pillow font."""
    for name in (("segoeuib.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf") if bold
                 else ("segoeui.ttf", "DejaVuSans.ttf", "Arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _wrap(draw, text, font, width, lines):
    """Break text into at most "lines" lines that fit the width. The last line ends with … when text is left."""
    out, line = [], ""
    for word in " ".join(text.split()).split(" "):
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            out.append(line)
            line = word
    out.append(line)
    if len(out) > lines:
        out = out[:lines]
        while out[-1] and draw.textlength(out[-1] + "…", font=font) > width:
            out[-1] = out[-1][:-1]
        out[-1] += "…"
    return [ln for ln in out if ln]


def report_picture(name):
    """Return the picture name of a line of the inspection log, or "" when it is not a plain file name.

    The app writes only plain names into the log. A log from another person can have a path
    or a network address. The report must not read from there.
    """
    name = name or ""
    return name if re.fullmatch(r'[^/\\:*?"<>|\x00-\x1f]+', name) and name.strip(". ") else ""


def pdf_report(rows, folder, out, title="Inspection report"):
    """Write the inspection report as a PDF file.

    rows    the lines of the inspection log, oldest first: dicts with the keys "time",
            "part", "result", "notes" and "picture" (a file name in folder).
    folder  the folder of the pictures.
    out     the path of the PDF file to write.

    The report is A4, upright, with six parts on a page, newest first. Each page is a
    picture inside the PDF, so the text cannot be selected or searched. A picture that
    is missing or cannot be read leaves an empty box. Returns the number of pages.
    """
    folder = Path(folder)
    W, H, M = 1240, 1754, 70                      # A4 at 150 dots per inch, and the page margin
    big, head, text, small = _font(40, True), _font(24, True), _font(20), _font(17)
    n = {k: sum(r["result"] == k for r in rows) for k in ("PASS", "FAIL", "CHECK")}
    rows = list(reversed(rows))
    pages = []
    cw, ch, top = (W - 2 * M - 40) // 2, 490, 200  # the size of one card, and where the cards start
    for first in range(0, max(1, len(rows)), 6):
        page = Image.new("RGB", (W, H), REPORT_PAGE)
        d = ImageDraw.Draw(page)
        d.text((M, M), title, fill=REPORT_TEXT, font=big)
        d.text((M, M + 58), f"{len(rows)} inspected: {n['PASS']} pass, {n['FAIL']} fail, {n['CHECK']} to check",
               fill=REPORT_DIM, font=text)
        d.line((M, M + 100, W - M, M + 100), fill=REPORT_LINE, width=2)
        for i, r in enumerate(rows[first:first + 6]):
            x, y = M + (i % 2) * (cw + 40), top + (i // 2) * (ch + 20)
            d.rectangle((x, y, x + cw, y + ch), outline=REPORT_LINE, width=2)
            box = (cw - 24, 290)
            try:
                with open_picture(folder / report_picture(r["picture"])) as im:
                    im = im.convert("RGB")
                    im.thumbnail(box, Image.LANCZOS)
                    page.paste(im, (x + 12 + (box[0] - im.width) // 2, y + 12 + (box[1] - im.height) // 2))
            except OSError:
                d.rectangle((x + 12, y + 12, x + 12 + box[0], y + 12 + box[1]), fill=REPORT_EMPTY)
            ty = y + 12 + box[1] + 12
            for ln in _wrap(d, r["part"], head, cw - 24, 1):
                d.text((x + 12, ty), ln, fill=REPORT_TEXT, font=head)
            ty += 36
            d.text((x + 12, ty), r["result"], fill=RESULTS.get(r["result"], RESULTS["CHECK"]), font=head)
            d.text((x + 12 + d.textlength(r["result"] + "  ", font=head), ty + 5), r["time"],
                   fill=REPORT_DIM, font=small)
            ty += 38
            for ln in _wrap(d, r.get("notes", ""), text, cw - 24, 3):
                d.text((x + 12, ty), ln, fill=REPORT_TEXT, font=text)
                ty += 26
        d.text((M, H - M), f"Page {len(pages) + 1} of {max(1, math.ceil(len(rows) / 6))}", fill=REPORT_DIM,
               font=small)
        pages.append(page)
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    return len(pages)
