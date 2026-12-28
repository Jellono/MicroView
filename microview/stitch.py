"""Live stitching: join the frames of a moving part into one large picture.

Author: David Libby

A microscope sees only a small area. The user moves the part slowly below the lens, and
the Stitcher puts each new piece of the part in its place on a growing picture, the
"mosaic". Because the scale of the camera does not change, a measurement on the mosaic
uses the same calibration as the live picture.

How it works:

1. Position. Each camera frame is compared with the last piece that went into the
   mosaic (the "key frame"). Phase correlation gives the shift between the two, on
   small grey copies of the pictures, so it is fast. Only a shift is found: the part
   must slide, not turn.
2. Check. Phase correlation can give a wrong answer, mostly on blurred pictures and on
   patterns that repeat, such as a grid. So the two pictures are laid over each other
   with the shift found, and the overlapping area must really look the same. A frame
   that fails the check is skipped.
3. Paste. When the part has moved far enough from the key frame, the frame is pasted
   into the mosaic and becomes the new key frame. The edge of a pasted frame fades
   into what is there already, so the seams do not show.

This module has no user interface. The app calls add() for each new camera frame and
reads "state" to tell the user what to do.
"""
import cv2
import numpy as np

# States of the Stitcher after add(), for the message to the user.
START, OK, ADDED, LOST, FULL = "start", "ok", "added", "lost", "full"

MAX_PIXELS = 64_000_000        # the largest mosaic. 64 megapixels use about 260 MB of memory
SMALL = 320                    # the width of the grey copies that give the position
STEP = 0.18                    # paste a frame when it moved this part of the frame size from the key frame
MAX_SHIFT = 0.45               # a larger shift from the key frame cannot be measured reliably
MIN_MATCH = 0.55               # how alike the overlapping areas must be (1 is the same picture)
FEATHER = 0.08                 # the part of the frame size over which a pasted edge fades in


class Stitcher:
    """Builds one large picture from the frames of a part that moves below the microscope.

    Use: make one, call add(frame) for each new camera frame, then take result().
    All frames must have the size of the first frame.

    Attributes for the caller, all read-only:
        state    START before the first frame, then OK (position known), ADDED (this frame
                 was pasted), LOST (position not found: the user must move back) or FULL
                 (the mosaic has reached its largest size).
        pieces   how many frames are in the mosaic.
        pos      (x, y) of the top left corner of the current view, in mosaic pixels.
    """

    def __init__(self, max_pixels=MAX_PIXELS):
        """Prepare an empty mosaic. max_pixels limits its size (width times height)."""
        self.max_pixels = max_pixels
        self.state, self.pieces = START, 0
        self.canvas = self.mask = None      # the mosaic (BGR) and where it has content (0 or 255)
        self.origin = (0, 0)                # canvas position of mosaic point (0, 0)
        self.box = (0, 0, 0, 0)             # the box around all pasted frames, in mosaic positions
        self.pos = (0, 0)                   # the current view
        self.key_pos = (0, 0)               # the key frame: its place in the mosaic,
        self.key_small = None               # and its small grey copy
        self.size = None                    # (width, height) of a frame
        self.window = self.weight = None    # set up with the first frame
        self.lost = 0                       # how many frames in a row had no position

    # ---- position
    def small(self, frame):
        """Return the small grey float copy of a frame that the position search works on."""
        w, h = self.size
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        return cv2.resize(grey, (SMALL, max(8, round(SMALL * h / w))), interpolation=cv2.INTER_AREA).astype(np.float32)

    @staticmethod
    def match(a, b, dx, dy):
        """Return how alike a and b are where they overlap, when b lies at (dx, dy) on a. 1 means the same.

        This is the normalised correlation of the two overlapping areas. It does not change
        with brightness or contrast. A flat area with no detail gives 0.
        """
        h, w = a.shape
        dx, dy = round(dx), round(dy)
        x0, y0, x1, y1 = max(0, dx), max(0, dy), min(w, w + dx), min(h, h + dy)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return 0.0
        pa, pb = a[y0:y1, x0:x1], b[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
        pa, pb = pa - pa.mean(), pb - pb.mean()
        norm = float(np.sqrt((pa * pa).sum() * (pb * pb).sum()))
        return float((pa * pb).sum()) / norm if norm > 1e-3 else 0.0

    def locate(self, small):
        """Find where the frame lies relative to the key frame.

        Returns (dx, dy) in full frame pixels, or None when no position passes the check.
        """
        # Give copies. Some builds of OpenCV multiply the pictures by the window in place, when
        # their size needs no padding (320x180 for example). That would damage the key frame.
        (sx, sy), _ = cv2.phaseCorrelate(self.key_small.copy(), small.copy(), self.window)
        # phaseCorrelate gives the movement of the picture content. The view moved the
        # opposite way: content that went left means the view went right on the part.
        dx, dy = -sx, -sy
        h, w = small.shape
        if abs(dx) > w * MAX_SHIFT or abs(dy) > h * MAX_SHIFT:
            return None
        if self.match(self.key_small, small, dx, dy) < MIN_MATCH:
            return None
        scale = self.size[0] / w
        return dx * scale, dy * scale

    # ---- the mosaic
    def room(self, x, y):
        """Make sure the canvas holds a frame at mosaic position (x, y). Return False when the mosaic is full.

        The canvas grows by at least half a frame on the side that needs it, so it is not
        copied for each pasted frame.
        """
        w, h = self.size
        ch, cw = self.canvas.shape[:2]
        cx, cy = x + self.origin[0], y + self.origin[1]
        left, top = max(0, -cx), max(0, -cy)
        right, bottom = max(0, cx + w - cw), max(0, cy + h - ch)
        if not (left or top or right or bottom):
            return True
        left, right = (max(v, w // 2) if v else 0 for v in (left, right))
        top, bottom = (max(v, h // 2) if v else 0 for v in (top, bottom))
        if (cw + left + right) * (ch + top + bottom) > self.max_pixels:
            return False
        self.canvas = cv2.copyMakeBorder(self.canvas, top, bottom, left, right, cv2.BORDER_CONSTANT, value=0)
        self.mask = cv2.copyMakeBorder(self.mask, top, bottom, left, right, cv2.BORDER_CONSTANT, value=0)
        self.origin = (self.origin[0] + left, self.origin[1] + top)
        return True

    def paste(self, frame, x, y):
        """Put a frame into the mosaic at (x, y), and fade its edge into the content that is there."""
        w, h = self.size
        cx, cy = x + self.origin[0], y + self.origin[1]
        area = self.canvas[cy:cy + h, cx:cx + w]
        have = self.mask[cy:cy + h, cx:cx + w]
        # Where the mosaic is empty the frame goes in whole. Where it has content, the frame
        # counts with its weight: 0 at the edge of the frame, 1 inside.
        alpha = np.where(have > 0, self.weight, 1.0).astype(np.float32)[..., None]
        area[:] = (area * (1 - alpha) + frame * alpha + 0.5).astype(np.uint8)
        have[:] = 255

    def add(self, frame):
        """Take one camera frame (BGR). Return the new state.

        The first frame starts the mosaic. A later frame is pasted when the part has moved
        far enough. A frame with another size than the first is an error of the caller.
        """
        if self.state == FULL:
            return FULL
        if self.size is None:
            h, w = frame.shape[:2]
            self.size = (w, h)
            self.key_small = self.small(frame)
            self.window = cv2.createHanningWindow(self.key_small.shape[::-1], cv2.CV_32F)
            # The paste weight: the distance to the nearest edge, as a part of the feather width.
            fx = np.minimum(np.arange(w), np.arange(w)[::-1]) / max(1.0, w * FEATHER)
            fy = np.minimum(np.arange(h), np.arange(h)[::-1]) / max(1.0, h * FEATHER)
            self.weight = np.clip(np.minimum.outer(fy, fx), 0, 1).astype(np.float32)
            self.canvas, self.mask = frame.copy(), np.full((h, w), 255, np.uint8)
            self.box = (0, 0, w, h)
            self.pieces, self.state = 1, ADDED
            return self.state
        if frame.shape[1::-1] != self.size:
            raise ValueError("all frames of a mosaic must have one size")
        small = self.small(frame)
        shift = self.locate(small)
        if shift is None:
            self.lost += 1
            # One bad frame (shake, blur) is normal. The user hears about it only when it lasts.
            self.state = LOST if self.lost >= 4 else OK
            return self.state
        self.lost = 0
        x, y = round(self.key_pos[0] + shift[0]), round(self.key_pos[1] + shift[1])
        self.pos, self.state = (x, y), OK
        w, h = self.size
        if abs(shift[0]) >= w * STEP or abs(shift[1]) >= h * STEP:
            if not self.room(x, y):
                self.state = FULL
                return FULL
            self.paste(frame, x, y)
            b = self.box
            self.box = (min(b[0], x), min(b[1], y), max(b[2], x + w), max(b[3], y + h))
            self.key_pos, self.key_small = (x, y), small
            self.pieces += 1
            self.state = ADDED
        return self.state

    # ---- results
    @property
    def bounds(self):
        """The rectangle (x, y, width, height) of the content on the canvas.

        Frames are pasted whole, so the content is the box around all pasted frames. It is
        kept up to date by add(), which is much faster than a search of the mask.
        """
        x0, y0, x1, y1 = self.box
        return x0 + self.origin[0], y0 + self.origin[1], x1 - x0, y1 - y0

    def extent(self):
        """Return (width, height) of the content of the mosaic in pixels, or (0, 0) when it is empty."""
        if self.mask is None:
            return 0, 0
        return self.bounds[2:]

    def result(self):
        """Return the mosaic as one BGR picture, cut to its content. None before the first frame.

        Areas that the microscope never saw stay black.
        """
        if self.canvas is None:
            return None
        x, y, w, h = self.bounds
        return self.canvas[y:y + h, x:x + w].copy()

    def preview_view(self, longest=220):
        """Return only the rectangle of the current view on the preview picture. Faster than preview()."""
        x, y, w, h = self.bounds
        s = longest / max(w, h)
        vx, vy = self.pos[0] + self.origin[0] - x, self.pos[1] + self.origin[1] - y
        fw, fh = self.size
        return tuple(round(v * s) for v in (vx, vy, vx + fw, vy + fh))

    def preview(self, longest=220):
        """Return a small copy of the mosaic and the rectangle of the current view on it.

        longest  the length of the longer side of the copy, in pixels.
        Returns (picture, (x0, y0, x1, y1)), or (None, None) before the first frame. The app
        shows this as a map while the user moves the part.
        """
        if self.canvas is None:
            return None, None
        x, y, w, h = self.bounds
        s = longest / max(w, h)
        small = cv2.resize(self.canvas[y:y + h, x:x + w], (max(1, round(w * s)), max(1, round(h * s))),
                           interpolation=cv2.INTER_AREA)
        return small, self.preview_view(longest)
