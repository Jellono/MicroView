"""Line up a picture with the reference picture, for the Compare tab.

A part is never put below the lens in exactly the same position. Without a correction, each
edge of the part then counts as a difference. Aligner finds how much the new picture is moved
and turned, so that the app can compare the same places of the two parts.

The search works on small grey copies and has two steps:
    1. A rough position: the last result, corners that both pictures have (ORB), or the shift
       that fits best (phase correlation).
    2. The exact position: findTransformECC() moves and turns the picture in small steps until
       the two pictures correlate best. It does not depend on the brightness of the light.
The correlation at the end tells how reliable the result is.

A position is a 2x3 matrix that gives, for a point in the reference, the same point in the new
picture. The zoom must be the same for both: only a difference in size up to 6 % is corrected.

local() does the same for the surroundings of one marked area.

Author: David Libby
"""
import math

import cv2
import numpy as np

WIDTH = 480                               # the width of the small copies, in pixels
GOOD = 0.75                               # the lowest correlation that counts as a match
SURE = 0.92                               # from this value on, no other start position is tried
OVERLAP = 0.5                             # the part of the reference that must be in view


def small_grey(img):
    """Return a picture as a small grey copy with little noise."""
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h = max(8, round(WIDTH * g.shape[0] / g.shape[1]))
    return cv2.GaussianBlur(cv2.resize(g, (WIDTH, h), interpolation=cv2.INTER_AREA), (3, 3), 0)


class Aligner:
    """Finds the position of pictures relative to one reference picture.

        score  the correlation of the last result, from 0 to 1.
        last   the last position on the small copies, or None. The next search starts there.
    Used on the engine thread only.
    """

    def __init__(self, ref):
        """ref is the reference picture. The marks of its details are found one time, here."""
        self.scale = ref.shape[1] / WIDTH
        self.ref = small_grey(ref)
        self.flat = float(self.ref.std()) < 3      # a picture without details fits everywhere
        self.orb = cv2.ORB_create(700, fastThreshold=8)
        self.points, self.marks = self.orb.detectAndCompute(self.ref, None)
        self.window = cv2.createHanningWindow(self.ref.shape[::-1], cv2.CV_32F)
        self.last, self.score = None, 0.0

    def find(self, img):
        """Return the position of img as a 2x3 matrix for full-size pixels, or None without a reliable match."""
        self.score = 0.0
        if self.flat:
            return None
        g = small_grey(img)
        if g.shape != self.ref.shape or g.std() < 3:
            self.last = None
            return None
        best, top = None, 0.0
        for start in (lambda: self.last, lambda: self._corners(g), lambda: self._shift(g),
                      lambda: np.eye(2, 3, dtype=np.float32)):
            m = start()
            if m is None:
                continue
            m, score = self._refine(g, m)
            if score > top:
                best, top = m, score
            if top >= SURE:
                break
        self.score = top
        self.last = best if top >= GOOD else None
        return None if self.last is None else self._full(self._stretch(g, self.last, top))

    def _stretch(self, g, m, score):
        """Correct a small difference in size and tilt. Returns m itself when that does not fit better.

        A part that is a little higher or a new focus changes the size by about 1 %. The next
        search does not start from this result, so an error cannot grow from picture to picture.
        """
        try:
            stop = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 1e-4)
            new, fine = cv2.findTransformECC(self.ref, g, m.astype(np.float32).copy(), cv2.MOTION_AFFINE, stop, None, 3)
        except cv2.error:
            return m
        size = np.linalg.svd(fine[:, :2], compute_uv=False)
        # A missing part gives a tiny gain with a wrong size. So the gain must be clear.
        return fine if new > score + 0.01 and 0.94 < size.min() and size.max() < 1.06 else m

    def _refine(self, g, m):
        """Improve the rough position m. Returns (position, correlation). The correlation is 0 without a match."""
        try:
            stop = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-4)
            score, m = cv2.findTransformECC(self.ref, g, m.astype(np.float32).copy(), cv2.MOTION_EUCLIDEAN, stop,
                                            None, 3)
        except cv2.error:                 # it did not come to an end: this start was wrong
            return m, 0.0
        if not math.isfinite(score) or inside(m, self.ref.shape).mean() < OVERLAP * 255:
            return m, 0.0
        return m, float(score)

    def _corners(self, g):
        """Return the rough position from corners that both pictures have, or None."""
        points, marks = self.orb.detectAndCompute(g, None)
        if self.marks is None or marks is None or len(points) < 8 or len(self.points) < 8:
            return None
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(self.marks, marks)
        if len(pairs) < 8:
            return None
        a = np.float32([self.points[p.queryIdx].pt for p in pairs])
        b = np.float32([points[p.trainIdx].pt for p in pairs])
        m, used = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=4, maxIters=1500)
        if m is None or used.sum() < 8:
            return None
        size = math.hypot(m[0, 0], m[1, 0])
        if not 0.9 < size < 1.1:          # the zoom is the same, so a different size is a wrong match
            return None
        c, s = m[0, 0] / size, m[1, 0] / size
        turn = np.array([[c, -s], [s, c]])
        k = used.ravel() > 0
        move = b[k].mean(axis=0) - turn @ a[k].mean(axis=0)
        return np.column_stack([turn, move])

    def _shift(self, g):
        """Return the rough position as a shift only, for a picture with few corners."""
        (x, y), _ = cv2.phaseCorrelate(self.ref.astype(np.float32), g.astype(np.float32), self.window.copy())
        return np.array([[1, 0, x], [0, 1, y]], np.float32)

    def _full(self, m):
        """Change a position on the small copies into one for full-size pixels."""
        return full_size(m, self.scale)   # the centre of a small pixel is between full-size pixels


def local(img, ref, box, seen, own, reach=20):
    """Line up the surroundings of one area again, after the whole picture is lined up.

    Parts of different height move by different amounts in the picture, like near and far
    things when you move your head. So one position for the whole picture can be right for
    the base and wrong for a circuit board on it.

    img, ref  small grey pictures. img is lined up with ref as a whole.
    box       (x0, y0, x1, y1), the area in pixels of the small pictures.
    seen      a mask of the same size, 255 where img shows the part.
    own       True also uses the area itself. False uses only its surroundings, so a missing
              part does not disturb the search.
    reach     how far the area can be from its place, in pixels of the small pictures.

    Returns (position, correlation). The position is a 2x3 matrix like that of Aligner, but
    in small pixels. It is None when there is nothing to search with.
    """
    h, w = ref.shape
    x0, y0, x1, y1 = box
    edge = max(24, (x1 - x0) // 2, (y1 - y0) // 2)
    left, top, right, low = max(0, x0 - edge), max(0, y0 - edge), min(w, x1 + edge), min(h, y1 + edge)
    want, use = ref[top:low, left:right], (seen[top:low, left:right] > 0).astype(np.float32)
    if not own:
        use[y0 - top:y1 - top, x0 - left:x1 - left] = 0
    if cv2.countNonZero(use) < 300 or float(want[use > 0].std()) < 4:
        return None, 0.0
    field = cv2.copyMakeBorder(img, reach, reach, reach, reach, cv2.BORDER_REPLICATE)[
        top:low + 2 * reach, left:right + 2 * reach]
    fit = cv2.matchTemplate(field, want, cv2.TM_CCOEFF_NORMED, mask=use)
    fit[~np.isfinite(fit)] = -1
    _, score, _, (px, py) = cv2.minMaxLoc(fit)
    m = np.array([[1, 0, px], [0, 1, py]], np.float32)
    # Then correct a small turn and a small difference in size.
    usable = np.full(field.shape, 255, np.uint8)
    if not own:
        usable[y0 - top + py:y1 - top + py, x0 - left + px:x1 - left + px] = 0
    try:
        stop = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 15, 1e-3)
        _, fine = cv2.findTransformECC(want, field, m.copy(), cv2.MOTION_AFFINE, stop, usable, 3)
        mid = np.array([(x0 + x1) / 2 - left, (y0 + y1) / 2 - top])
        off = np.linalg.norm((fine - m)[:, :2] @ mid + (fine - m)[:, 2])
        if off < 3 and np.abs(fine[:, :2] - np.eye(2)).max() < 0.06:
            m = fine
    except cv2.error:                     # it did not come to an end: keep the simple shift
        pass
    a, start = m[:, :2].astype(float), np.array([left, top], float)
    return np.column_stack([a, m[:, 2] + start - reach - a @ start]), float(score)


def full_size(m, s):
    """Change a position on copies that are s times smaller into one for full-size pixels."""
    turn, half = m[:, :2].astype(float), np.full(2, (s - 1) / 2)
    return np.column_stack([turn, m[:, 2] * s + half - turn @ half])


def warp(img, m, border=cv2.BORDER_CONSTANT):
    """Return img moved and turned to fit the reference. Places outside img are black."""
    return cv2.warpAffine(img, m, img.shape[1::-1], flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=border)


def inside(m, shape):
    """Return a mask of the size of the reference: 255 where the new picture has a pixel for that place."""
    full = np.full(shape[:2], 255, np.uint8)
    return cv2.warpAffine(full, m, shape[1::-1], flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
