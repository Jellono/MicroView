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
picture. The size is not changed, because the zoom must be the same for both.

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
        return None if self.last is None else self._full(self.last)

    def _refine(self, g, m):
        """Improve the rough position m. Returns (position, correlation). The correlation is 0 without a match."""
        try:
            stop = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-4)
            score, m = cv2.findTransformECC(self.ref, g, m.astype(np.float32).copy(), cv2.MOTION_EUCLIDEAN, stop, None, 3)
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
        s, turn = self.scale, m[:, :2].astype(float)
        half = np.full(2, (s - 1) / 2)    # the centre of a small pixel is between full-size pixels
        return np.column_stack([turn, m[:, 2] * s + half - turn @ half])


def warp(img, m, border=cv2.BORDER_CONSTANT):
    """Return img moved and turned to fit the reference. Places outside img are black."""
    return cv2.warpAffine(img, m, img.shape[1::-1], flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=border)


def inside(m, shape):
    """Return a mask of the size of the reference: 255 where the new picture has a pixel for that place."""
    full = np.full(shape[:2], 255, np.uint8)
    return cv2.warpAffine(full, m, shape[1::-1], flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
