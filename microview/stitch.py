"""Live stitching: join the frames of a moving part into one large picture.

Author: David Libby

A microscope sees only a small area. The user moves the part slowly below the lens, and
the Stitcher puts each new piece of the part in its place on a growing picture, the
"mosaic". Because the scale of the camera does not change, a measurement on the mosaic
uses the same calibration as the live picture.

How it works:

1. Position. Each camera frame is compared with the last piece that went into the
   mosaic (the "key frame"). Phase correlation gives the shift between the two, on
   small grey copies of the pictures, so it is fast. This position is an estimate: it
   shows the user where the view is, and it tells step 5 where to look.
2. Check. Phase correlation can give a wrong answer, mostly on blurred pictures and on
   patterns that repeat, such as a grid. So the two pictures are laid over each other
   with the shift found, and the overlapping area must really look the same.
3. Second chance. A hand does not move evenly. When the key frame gives no position, the
   frame before this one is tried: two frames in a row are always close to each other.
4. Find again. When the position stays lost, the frame is searched for in a small copy of
   the whole mosaic. So the user can move back to any area that is stitched, not only to
   the last piece.
5. Wait and confirm. A frame goes into the mosaic only when three things are true:
       - The move is slow enough, and the focus is settled. A microscope with autofocus
         gives soft pictures for a moment after each move, and the size of the picture
         changes a little while the focus moves. Such frames are not used.
       - The frame is about as sharp as the content that is there.
       - The fine details of the frame (corners of lines, dots, scratches) are found again
         in the mosaic, and they all agree on one position. This also gives the small
         turn and the small change of size of the frame, and the frame is corrected for
         both. A hole in the mosaic is better than a piece in a wrong place: the user can
         move back and fill a hole.
6. Paste. When the part has moved far enough from the key frame, the frame is pasted
   into the mosaic and becomes the new key frame. Three rules keep the mosaic good:
       - The brightness of the frame is first made equal to the content that is there,
         because a camera changes its exposure all the time.
       - Content that is there stays, unless the new frame is clearly sharper at that
         place. So a frame that is blurred by a fast move cannot damage a sharp area,
         and a slow second pass repairs a blurred area.
       - The new piece fades into the content next to it, so the seams do not show.

7. Line up. Each piece adds a small error to the position. When the user finishes,
   finish() moves all pieces together until they fit best, and draws the mosaic again
   from the kept pieces. See microview/lineup.py.

This module has no user interface. The app calls add() for each new camera frame and
reads "state" to tell the user what to do.
"""
import math

import cv2
import numpy as np

from . import lineup

# States of the Stitcher after add(), for the hint to the user. See the class Stitcher.
START, OK, ADDED, LOST, FULL = "start", "ok", "added", "lost", "full"
FOCUS, TOO_FAST, UNSURE, TURNED, HEIGHT = "focus", "fast", "unsure", "turned", "height"

MAX_PIXELS = 120_000_000       # the largest mosaic, with its spare edge. 120 megapixels use about 480 MB of memory
PIECE_QUALITY = 95             # the JPEG quality of the kept pieces
PIECE_BYTES = 600_000_000      # the most memory for the kept pieces. Above it, finish() gives the live mosaic
LINE_UP_FROM = 0.002           # finish() draws again when the pieces are off by more than this part of the width
HOLE = 0.25                    # a pixel of the map is empty when this part of its mosaic pixels is empty
STRIPE = 6                     # the width of a stripe in the empty areas of the map, in pixels
ANT = 4                        # the length of a dash of the moving line on the map, in pixels
NEAR_FULL = 0.85               # from this part of the largest size, the user gets a warning
SMALL = 320                    # the width of the grey copies that give the position
STEP = 0.18                    # paste a frame when it moved this part of the frame size from the key frame
MAX_SHIFT = 0.45               # a larger shift from the key frame cannot be measured reliably
MIN_MATCH = 0.55               # how alike the overlapping areas must be (1 is the same picture)
FEATHER = 0.08                 # the part of the frame size over which a pasted edge fades in
LOST_AFTER = 4                 # frames in a row without a position before the user hears about it
FIND_WIDTH = 160               # the width of a frame in the small copy of the mosaic that find() searches
FIND_MATCH = 0.4               # how alike the frame and a place in that copy must be to look closer
FIND_COVER = 0.5               # the part of the frame that must lie on stitched content to find the position again
SHARPER = 1.3                  # a new piece replaces content that is there only when it is this many times sharper
SHARPER_AT_REST = 1.15         # a view that does not move needs less: its sharpness is measured more surely
SHARP_ENOUGH = 0.75            # a frame with less than this part of the sharpness of the content below it waits
FOCUS_STEADY = 0.12            # the focus is steady when the sharpness changes less than this between two frames
SETTLE = 2                     # so many steady frames in a row before a frame can go into the mosaic
FAST = 0.08                    # a move of more than this part of the frame width between two frames is too fast
FIX_WIDTH = 640                # the width of the frame copy in which fix() looks for details
FIX_MARGIN = 0.3               # fix() looks this part of the frame size around the estimated position
FIX_DETAILS = 1500             # the largest number of details that fix() takes from one picture
SAME = 3.0                     # the grid for kept details, in pixels of the frame copy: one detail for each cell
KEEP = 1500                    # so many details of each pasted frame are kept, see keep()
FIX_RATIO = 0.75               # a detail counts when its best partner is this much better than the second best
FIX_MIN = 12                   # so many details must agree on one position. Real frames of a wrong place gave 7 at most
FIX_PIXELS = 2.0               # and they agree when they are within this distance, in pixels of the frame copy
MAX_TURN = 25.0                # degrees: a frame that is turned more against the mosaic is refused
MAX_ZOOM = 0.3                 # a frame that is this part larger or smaller than the mosaic is refused. In real runs
                               # the hand changed the height of the microscope, and the size, by up to 9 %
PATIENCE = 25                  # after so many frames at rest a soft frame is taken too: this focus will not get better
AGREE = 0.05                   # two estimates of the position agree within this part of the frame width
REST = 0.004                   # at rest: a move of less than this part of the frame width between two frames
RETRY = 3                      # frames to wait after fix() found no position, because fix() costs time
FINE = 0.03                    # the last correction of a position is at most this part of the frame width
FIND_AFTER = 3                 # after so many tries of fix() without a position, search the whole mosaic
GAIN = (0.6, 1.6)              # the limits for the brightness correction of a frame
PAUSE = 8                      # after a replacement at rest: so many frames more before the next check
IMPROVE_EVERY = 8              # while the part does not move far: look each so many frames for a sharper picture
IMPROVE_AREA = 0.1             # and paste it when it is sharper on this part of its area


class Stitcher:
    """Builds one large picture from the frames of a part that moves below the microscope.

    Use: make one, call add(frame) for each new camera frame, then take result().
    All frames must have the size of the first frame.

    Attributes for the caller, all read-only:
        state    START before the first frame, then one of:
                 OK        the position is known, and there is nothing to paste.
                 ADDED     this frame was pasted.
                 TOO_FAST  a new piece is due, but the part moves too fast.
                 FOCUS     a new piece is due, but the focus is not settled or the frame is soft.
                 UNSURE    a new piece is due, but its details do not confirm the position.
                 TURNED    as UNSURE, and the cause is known: the view is turned by more than MAX_TURN.
                 HEIGHT    as UNSURE, and the cause is known: the height of the microscope changed,
                           so the picture is larger or smaller by more than MAX_ZOOM.
                 LOST      the position is not found: the user must move back to a stitched area.
                 FULL      the mosaic has reached its largest size.
                 In the states TOO_FAST, FOCUS, UNSURE, TURNED, HEIGHT and LOST nothing is pasted.
        pieces   how many frames are in the mosaic.
        pos      (x, y) of the top left corner of the current view, in mosaic pixels.
        speed    the move since the frame before, as a part of the frame width. None when
                 it could not be measured.
        turn     the turn of the last frame that fix() measured, in degrees.
        zoom     the size of that frame against the mosaic. 1 is equal, 1.1 is 10 % larger.
    """

    def __init__(self, max_pixels=MAX_PIXELS):
        """Prepare an empty mosaic. max_pixels limits its size (width times height)."""
        self.max_pixels = max_pixels
        self.state, self.pieces = START, 0
        self.canvas = self.mask = None      # the mosaic (BGR) and where it has content (0 or 255)
        self.origin = (0, 0)                # canvas position of mosaic point (0, 0)
        self.size = None                    # (width, height) of a frame
        self.pos = (0, 0)
        self.key_small, self.key_pos = None, (0, 0)
        self.prev_small, self.prev_pos = None, (0, 0)   # the last frame with a position, see add()
        self.window = self.weight = None    # set up with the first frame
        self.inner = None                   # the cells of a frame that paste() can replace: not those at its edge
        self.lost = 0                       # how many frames in a row had no position
        # The sharpness of the content, in cells of "cell" x "cell" pixels of the canvas. 0 where
        # the mosaic is empty. paste() compares a new frame with it.
        self.cell, self.sharp = 1, None
        # The kept details of the pieces: for each piece the places on the mosaic and the
        # descriptions of its new details. "mark_all" is all of them joined, made when needed.
        self.marks, self.mark_cells, self.mark_all = [], set(), None
        # The pieces for the line-up at the end, and their memory. None: they became too large.
        self.placed, self.placed_bytes = [], 0
        self.off = None                     # after finish(): the error of the pieces (before, after) in pixels
        self.fresh = None                   # the details of the frame that fix() confirmed last, for keep()
        self.still = 0                      # frames since the last paste, for the search for a sharper picture
        self.last_small = None              # the frame before this one, with or without a position
        self.focus, self.steady = 0.0, 0    # the sharpness of that frame, and how many frames in a row were steady
        self.rest = 0                       # how many frames in a row the view did not move
        self.speed, self.turn = None, 0.0
        # Why fix() refused the last frame: TURNED (its turn), HEIGHT (its size), or None.
        self.turned = None
        self.zoom = 1.0                     # the size of the last frame against the mosaic, 1 is equal
        self.cause = None                   # while lost: the cause that the last search of the mosaic gave
        self.wait = self.unsure = 0         # frames until fix() runs again, and its tries without a position
        # How the frame is turned and sized against the mosaic, from the last fix(): a move of
        # d pixels in the frame is a move of "lin @ d" pixels on the mosaic.
        self.lin = np.eye(2)
        # The search for details. SIFT finds the same detail again after a turn, a change of
        # size or a change of focus. On real frames of a banknote 93 of its details agreed on
        # the true position, against 9 of the faster ORB details. ORB is the reserve for a
        # build of OpenCV without SIFT.
        if hasattr(cv2, "SIFT_create"):
            self.finder, self.pairs = cv2.SIFT_create(nfeatures=FIX_DETAILS), cv2.BFMatcher(cv2.NORM_L2)
        else:
            self.finder = cv2.ORB_create(nfeatures=FIX_DETAILS, fastThreshold=7)
            self.pairs = cv2.BFMatcher(cv2.NORM_HAMMING)

    # ---- position
    def small(self, frame):
        """Return the small grey float copy of a frame that the position search works on."""
        w, h = self.size
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        return cv2.resize(grey, (SMALL, max(8, round(SMALL * h / w))), interpolation=cv2.INTER_AREA).astype(np.float32)

    @staticmethod
    def match(a, b, dx, dy, valid=None):
        """Return how alike a and b are where they overlap, when b lies at (dx, dy) on a. 1 means the same.

        This is the normalised correlation of the two overlapping areas. It does not change
        with brightness or contrast. A flat area with no detail gives 0.
        valid  an array like a, True where a has real content. Only these pixels count.
        """
        h, w = a.shape
        dx, dy = round(dx), round(dy)
        x0, y0, x1, y1 = max(0, dx), max(0, dy), min(w, w + dx), min(h, h + dy)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return 0.0
        pa, pb = a[y0:y1, x0:x1], b[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
        if valid is not None:
            keep = valid[y0:y1, x0:x1]
            if keep.sum() < 256:
                return 0.0
            pa, pb = pa[keep], pb[keep]
        pa, pb = pa - pa.mean(), pb - pb.mean()
        norm = float(np.sqrt((pa * pa).sum() * (pb * pb).sum()))
        return float((pa * pb).sum()) / norm if norm > 1e-3 else 0.0

    def locate(self, ref, small, valid=None):
        """Find where the frame "small" lies relative to the picture "ref". Both are small grey copies.

        Returns (dx, dy) in full frame pixels, or None when no position passes the check.
        valid  see match().
        """
        # Give copies. Some builds of OpenCV multiply the pictures by the window in place, when
        # their size needs no padding (320x180 for example). That would damage the key frame.
        (sx, sy), _ = cv2.phaseCorrelate(ref.copy(), small.copy(), self.window)
        # phaseCorrelate gives the movement of the picture content. The view moved the
        # opposite way: content that went left means the view went right on the part.
        dx, dy = -sx, -sy
        h, w = small.shape
        if abs(dx) > w * MAX_SHIFT or abs(dy) > h * MAX_SHIFT:
            return None
        if self.match(ref, small, dx, dy, valid) < MIN_MATCH:
            return None
        scale = self.size[0] / w
        return dx * scale, dy * scale

    def pose(self, frame_details, map_details):
        """Find how a frame lies on the mosaic, from the details of both. Return a 2x3 matrix, or None.

        Each argument is (points, descriptions): an array with one (x, y) for each detail, and
        the array of the finder that describes each detail. The matrix takes a point of the
        frame to its point in the second set: a turn, one size factor and a shift.
        None means that fewer than FIX_MIN details agree, or that the turn or the size is
        above the limit. In the second case "turned" has the cause: TURNED or HEIGHT.
        """
        (p1, d1), (p2, d2) = frame_details, map_details
        self.turned = None
        if d1 is None or d2 is None or len(p1) < FIX_MIN or len(p2) < FIX_MIN:
            return None
        # A detail counts only when its best partner is clearly better than the second best.
        # A pattern that repeats gives many partners that are equally good, and drops out here.
        good = [m[0] for m in self.pairs.knnMatch(d1, d2, k=2)
                if len(m) == 2 and m[0].distance < FIX_RATIO * m[1].distance]
        if len(good) < FIX_MIN:
            return None
        src = np.float32([p1[m.queryIdx] for m in good])
        dst = np.float32([p2[m.trainIdx] for m in good])
        move, agree = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=FIX_PIXELS)
        if move is None:
            return None
        # Count the different points of the second set, not the matches. When the view is off
        # the map, many details can have one single point as their best partner. They then
        # "agree" on a frame of the size 0, and the user would get a wrong hint about the
        # height or the turn.
        if len({m.trainIdx for m, fits in zip(good, agree.ravel()) if fits}) < FIX_MIN:
            return None
        turn = math.degrees(math.atan2(move[1, 0], move[0, 0]))
        zoom = math.hypot(move[0, 0], move[1, 0])
        if abs(turn) > MAX_TURN or abs(zoom - 1.0) > MAX_ZOOM:
            self.turn, self.zoom = turn, zoom
            self.turned = TURNED if abs(turn) > MAX_TURN else HEIGHT
            return None
        return move

    def details(self, frame):
        """Find the fine details of a frame. Return (points, descriptions) and the size factor of the copy.

        The details are searched in a grey copy of the frame that is FIX_WIDTH wide, so the
        points are in pixels of that copy: a point times 1 / factor is a pixel of the frame.
        This is the slow part of stitching, about 50 ms. So it runs one time for a frame.
        """
        s = min(1.0, FIX_WIDTH / self.size[0])
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        if s < 1.0:
            grey = cv2.resize(grey, (max(8, round(grey.shape[1] * s)), max(8, round(grey.shape[0] * s))),
                              interpolation=cv2.INTER_AREA)
        points, about = self.finder.detectAndCompute(grey, None)
        if about is None:
            return (np.zeros((0, 2), np.float32), None), s
        return (np.float32([k.pt for k in points]), about), s

    def keep(self, found, move, s, shift=(0.0, 0.0)):
        """Remember the details of a frame that is in the mosaic, with their places on the mosaic.

        found  (points, descriptions) from details().
        move   the 2x3 matrix that takes a point of the frame copy to the mosaic, times s.
        shift  a last correction of the position, in mosaic pixels.
        The description of a detail does not change when the frame is turned. So the details
        of the frame as the camera gave it are also the details of the mosaic at that place,
        and the mosaic is never searched for details. That makes fix() and again() fast.
        Only the KEEP strongest details of a frame stay, to limit the memory and the time.
        """
        points, about = found
        if about is None or not len(points):
            return
        if len(points) > KEEP:                      # the finder gives the strongest details first
            points, about = points[:KEEP], about[:KEEP]
        places = ((points @ move[:, :2].T + move[:, 2]) / s + np.float32(shift)).astype(np.float32)
        # Pieces overlap, so most details of this frame are kept already. A detail that is kept
        # two times would be its own second best partner in pose(), and would not count.
        # "mark_cells" has the grid cells that hold a detail: one detail for each cell.
        cells = np.floor(places * (s / SAME)).astype(np.int64)
        new = np.zeros(len(places), bool)
        for i, cell in enumerate(map(tuple, cells)):
            if cell not in self.mark_cells:
                self.mark_cells.add(cell)
                new[i] = True
        if new.any():
            self.marks.append((places[new], about[new]))
            self.mark_all = None

    def remember(self, frame, found, move, s, shift=(0.0, 0.0)):
        """Keep a frame that went into the mosaic for the line-up at the end. Arguments: see keep().

        The frame is kept as the camera gave it, as a JPEG file in memory. When all pieces
        need more than PIECE_BYTES, they are dropped, and finish() gives the live mosaic.
        """
        if self.placed is None:
            return
        points, about = found
        picture = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, PIECE_QUALITY])[1]
        if about is not None and about.dtype != np.uint8:
            about = np.clip(about, 0, 255).astype(np.uint8)      # SIFT gives whole numbers from 0 to 255
        whole = np.eye(3)
        whole[:2] = move
        whole[:2, 2] = whole[:2, 2] / s + np.float64(shift)
        self.placed.append(lineup.Piece(picture, np.float64(points) / s, about, whole))
        self.placed_bytes += picture.nbytes + (0 if about is None else about.nbytes)
        if self.placed_bytes > PIECE_BYTES:
            self.placed = None

    def marks_near(self, x0, y0, x1, y1):
        """Return (places, descriptions) of the kept details in a rectangle of the mosaic. Both can be empty."""
        places, about = [], []
        for at, what in self.marks:
            if at[:, 0].max() < x0 or at[:, 0].min() > x1 or at[:, 1].max() < y0 or at[:, 1].min() > y1:
                continue
            near = (at[:, 0] >= x0) & (at[:, 0] <= x1) & (at[:, 1] >= y0) & (at[:, 1] <= y1)
            if near.any():
                places.append(at[near])
                about.append(what[near])
        if not places:
            return np.zeros((0, 2), np.float32), None
        return np.vstack(places), np.vstack(about)

    def again(self, frame, small, near=None):
        """Find the position of a frame anywhere on the mosaic. Return (x, y), or None.

        add() calls this when the estimate is lost or cannot be confirmed. The details of the
        frame are compared with the kept details of all pieces. fix() then makes the position
        exact. After that the search for the next frames starts from this frame, because the
        old key frame is far away.
        near  an estimated position (x, y) that still follows the move of the view. Then a
              result more than one frame away from it is refused: on a pattern that
              repeats, such as a grid, a square far away can look the same.
        """
        w, h = self.size
        found, s = self.details(frame)
        if not self.marks:                  # a mosaic without details, such as a flat surface
            return None
        if self.mark_all is None:           # joined one time, and again only after a new piece
            self.mark_all = np.vstack([m[0] for m in self.marks]), np.vstack([m[1] for m in self.marks])
        move = self.pose(found, (self.mark_all[0] * s, self.mark_all[1]))
        if move is None:
            return None
        mid = np.array([w * s / 2, h * s / 2])
        at = move[:, :2] @ mid + move[:, 2]
        x, y = round((at[0] - mid[0]) / s), round((at[1] - mid[1]) / s)
        if near is not None and (abs(x - near[0]) > w or abs(y - near[1]) > h):
            return None
        got = self.fix(frame, x, y, found)
        if got is None:
            return None
        self.key_small, self.key_pos = small, got[:2]
        return got[:2]

    def fix(self, frame, x, y, found=None):
        """Confirm the position of a frame with its fine details. Return (x, y, frame, valid), or None.

        (x, y) is the estimated mosaic position. The details of the frame are compared with
        the kept details of the mosaic around that place. The position counts only when at
        least FIX_MIN details agree on it. The details also give the turn and the change of
        size of the frame against the mosaic. The returned frame is corrected for both, so it
        fits the mosaic, and (x, y) is its exact position. "valid" is 255 where the corrected
        frame has content, and 0 in the corners that the turn left empty. It is None for a
        frame that needed no correction.
        found  the result of details() for this frame, when the caller has it already.
        None means: not confirmed. Then "turned" says if the cause was a turn or a size
        above the limits. Nothing may be pasted then.
        After a success, "fresh" holds what keep() needs when the frame goes into the mosaic.
        """
        w, h = self.size
        mx, my = w * FIX_MARGIN, h * FIX_MARGIN
        self.turned, self.fresh = None, None
        found, s = (found, min(1.0, FIX_WIDTH / w)) if found else self.details(frame)
        places, about = self.marks_near(x - mx, y - my, x + w + mx, y + h + my)
        if len(places) < FIX_MIN:
            return None
        move = self.pose(found, (places * s, about))
        if move is None:
            return None
        self.turn = math.degrees(math.atan2(move[1, 0], move[0, 0]))
        self.zoom = math.hypot(move[0, 0], move[1, 0])
        self.lin = move[:, :2].copy()
        # Where the middle of the frame lies on the mosaic. The frame is turned around its middle.
        mid = np.array([w * s / 2, h * s / 2])
        at = move[:, :2] @ mid + move[:, 2]
        nx, ny = round((at[0] - mid[0]) / s), round((at[1] - mid[1]) / s)
        valid = None
        if abs(self.turn) > 0.15 or abs(self.zoom - 1.0) > 0.002:
            mid = np.array([w / 2, h / 2])
            around = np.hstack([self.lin, (mid - self.lin @ mid)[:, None]])
            frame = cv2.warpAffine(frame, around, (w, h), flags=cv2.INTER_LINEAR)
            valid = cv2.warpAffine(np.full((h, w), 255, np.uint8), around, (w, h), flags=cv2.INTER_NEAREST)
            valid = cv2.erode(valid, np.ones((5, 5), np.uint8))       # the last pixels at the edge are mixed with black
        # The details give the position to about one pixel of the frame copy. The whole picture
        # gives it more exactly: compare the corrected frame with the content at that place.
        fine = None
        ref, there = self.content(nx, ny)
        if valid is not None:
            there &= cv2.resize(valid, there.shape[::-1], interpolation=cv2.INTER_AREA) > 250
        if there.mean() >= FIND_COVER:
            fine = self.locate(ref, self.small(frame), there)
            if fine is not None and max(abs(fine[0]), abs(fine[1])) > w * FINE:
                fine = None
        fine = (0.0, 0.0) if fine is None else (float(round(fine[0])), float(round(fine[1])))
        self.fresh = (found, move, s, fine)
        return nx + int(fine[0]), ny + int(fine[1]), frame, valid

    def content(self, x, y):
        """Return the content of the mosaic at (x, y) as a small grey copy of a frame, and where it is real.

        The second value is an array like the first, True where the mosaic has content. An
        empty area has the mean brightness of the content, so it does not look like an edge.
        The place can lie partly outside the canvas.
        """
        w, h = self.size
        ch, cw = self.canvas.shape[:2]
        cx, cy = x + self.origin[0], y + self.origin[1]
        x0, y0, x1, y1 = max(0, cx), max(0, cy), min(cw, cx + w), min(ch, cy + h)
        ref = np.zeros((h, w, 3), np.uint8)
        have = np.zeros((h, w), np.uint8)
        if x1 > x0 and y1 > y0:
            ref[y0 - cy:y1 - cy, x0 - cx:x1 - cx] = self.canvas[y0:y1, x0:x1]
            have[y0 - cy:y1 - cy, x0 - cx:x1 - cx] = self.mask[y0:y1, x0:x1]
        small = self.small(ref)
        valid = cv2.resize(have, small.shape[::-1], interpolation=cv2.INTER_AREA) > 250
        if valid.any():
            small[~valid] = small[valid].mean()
        return small, valid

    def soft(self, frame, x, y):
        """Return how sharp a frame is against the content of the mosaic below it at (x, y).

        1 means as sharp as the content, less means softer. It is 1 where the mosaic has
        almost no content below the frame. The frame can lie partly outside the canvas.
        """
        c = self.cell
        new = self.sharpness(frame)
        i, j = (y + self.origin[1]) // c, (x + self.origin[0]) // c
        i0, j0 = max(0, i), max(0, j)
        i1, j1 = min(self.sharp.shape[0], i + new.shape[0]), min(self.sharp.shape[1], j + new.shape[1])
        if i1 <= i0 or j1 <= j0:
            return 1.0
        old, new = self.sharp[i0:i1, j0:j1], new[i0 - i:i1 - i, j0 - j:j1 - j]
        there = old > 0
        if there.mean() < 0.05:
            return 1.0
        return float(np.median(new[there] / old[there]))

    def sharper_part(self, frame, x, y):
        """Return the part of a frame that is sharper than the content of the mosaic below it at (x, y).

        0 means no part, 1 means all of it. A cell of the sharpness map counts when the frame
        is SHARPER_AT_REST times sharper there. Cells without content do not count. Cells at the
        edge of the frame do not count: paste() fades the frame out there, so it cannot replace them.
        soft() gives one value for the whole frame. That hides a frame of which one part is
        much sharper and the other part is equal: this function finds it.
        """
        c = self.cell
        new = self.sharpness(frame)
        i, j = (y + self.origin[1]) // c, (x + self.origin[0]) // c
        i0, j0 = max(0, i), max(0, j)
        i1, j1 = min(self.sharp.shape[0], i + new.shape[0]), min(self.sharp.shape[1], j + new.shape[1])
        if i1 <= i0 or j1 <= j0:
            return 0.0
        old, new = self.sharp[i0:i1, j0:j1], new[i0 - i:i1 - i, j0 - j:j1 - j]
        inner = self.inner[i0 - i:i1 - i, j0 - j:j1 - j]
        return float(((new > old * SHARPER_AT_REST) & (old > 0) & inner).sum() / max(1, new.size))

    # ---- the mosaic
    def room(self, x, y):
        """Make sure the canvas holds a frame at mosaic position (x, y). Return False when the mosaic is full.

        The canvas grows by at least half a frame on the side that needs it, so it is not
        copied for each pasted frame. On the left and at the top it grows by whole cells of
        the sharpness map, so the cells stay in their places.
        """
        w, h = self.size
        ch, cw = self.canvas.shape[:2]
        cx, cy = x + self.origin[0], y + self.origin[1]
        left, top = max(0, -cx), max(0, -cy)
        right, bottom = max(0, cx + w - cw), max(0, cy + h - ch)
        if not (left or top or right or bottom):
            return True
        c = self.cell
        left, right = (-(-max(v, w // 2) // c) * c if v else 0 for v in (left, right))
        top, bottom = (-(-max(v, h // 2) // c) * c if v else 0 for v in (top, bottom))
        if (cw + left + right) * (ch + top + bottom) > self.max_pixels:
            return False
        self.canvas = cv2.copyMakeBorder(self.canvas, top, bottom, left, right, cv2.BORDER_CONSTANT, value=0)
        self.mask = cv2.copyMakeBorder(self.mask, top, bottom, left, right, cv2.BORDER_CONSTANT, value=0)
        self.origin = (self.origin[0] + left, self.origin[1] + top)
        sharp = np.zeros(self.cells(*self.canvas.shape[1::-1]), np.float32)
        old = self.sharp
        sharp[top // c:top // c + old.shape[0], left // c:left // c + old.shape[1]] = old
        self.sharp = sharp
        return True

    def cells(self, width, height):
        """Return the shape (rows, columns) of the sharpness map for a canvas of this size."""
        c = self.cell
        return -(-height // c) + 1, -(-width // c) + 1

    def sharpness(self, frame):
        """Return the sharpness of a frame, one value for each cell of the sharpness map that it covers.

        It is the mean strength of the fine detail around each point. The same part of the
        object gives a higher value when it is in focus and does not move.
        The small copy for the position is too coarse for this: a blur of some pixels does
        not show in it. So this works on the frame at half its size, which also takes away
        most of the noise of the camera.
        """
        w, h = self.size
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        half = cv2.resize(grey, (max(8, w // 2), max(8, h // 2)), interpolation=cv2.INTER_AREA)
        detail = np.abs(cv2.Laplacian(half, cv2.CV_32F))
        cells = cv2.resize(detail, (-(-w // self.cell), -(-h // self.cell)), interpolation=cv2.INTER_AREA)
        return cv2.blur(cells, (5, 5)) + 1e-3

    def paste(self, frame, x, y, only_better=False, valid=None):
        """Put a frame into the mosaic at (x, y). Return how sharp it is against the content below it.

        The result is 1 when the frame is as sharp as the content that is there, and less for
        a blurred frame. It is 1 when there is no content below the frame.
        only_better  paste only when the frame is sharper than the content on a part of its
                     area. Returns None when it is not.
        valid        from fix(): 255 where the frame has content. The other pixels of the
                     frame do not go into the mosaic. None: the whole frame has content.
        """
        w, h = self.size
        c = self.cell
        cx, cy = x + self.origin[0], y + self.origin[1]
        area = self.canvas[cy:cy + h, cx:cx + w]
        have = self.mask[cy:cy + h, cx:cx + w]
        new = self.sharpness(frame)
        old = self.sharp[cy // c:cy // c + new.shape[0], cx // c:cx // c + new.shape[1]]
        ok = None if valid is None else valid > 0
        # The cells of the sharpness map in which the frame has content.
        real = np.ones(new.shape, bool) if ok is None else \
            cv2.resize(valid, new.shape[::-1], interpolation=cv2.INTER_AREA) > 127
        there = (old > 0) & real
        # The brightness: make the frame like the content below it. Every 4th pixel is enough.
        gain = 1.0
        covered = have[::4, ::4] > 0
        if ok is not None:
            covered &= ok[::4, ::4]
        if covered.mean() > 0.05:
            a, b = float(area[::4, ::4][covered].mean()), float(frame[::4, ::4][covered].mean())
            gain = min(max(a / max(b, 1.0), GAIN[0]), GAIN[1])
        new = new * gain                    # a brighter picture has stronger detail
        ratio = float(np.median(new[there] / old[there])) if there.any() else 1.0
        better = (new > old * (SHARPER_AT_REST if only_better else SHARPER)) & there
        if only_better and (better & self.inner).mean() < IMPROVE_AREA:
            return None
        # alpha: how much of the frame goes into each pixel. In an empty area: all of it.
        # On content: only where the frame is sharper, and not at the edge of the frame. Next
        # to an empty area the frame fades in, so there is no seam around the new part.
        # alpha is made at a quarter of the size, because it is a soft picture. That is faster.
        full = have[::4, ::4] > 0
        qh, qw = full.shape
        alpha = cv2.resize(cv2.blur(better.astype(np.float32), (3, 3)), (qw, qh), interpolation=cv2.INTER_LINEAR)
        alpha *= self.weight[::4, ::4]
        if not full.all():
            far = cv2.distanceTransform(full.astype(np.uint8), cv2.DIST_L2, 3) * 4
            alpha = np.maximum(alpha, 1.0 - np.minimum(far / max(1.0, w * FEATHER), 1.0))
        if ok is not None:
            alpha *= ok[::4, ::4]
        # Most of a frame lies on content that stays. Work only on the box that changes.
        bx, by, bw, bh = cv2.boundingRect((alpha > 0).astype(np.uint8))
        if bw and bh:
            x0, y0 = max(0, bx * 4 - 4), max(0, by * 4 - 4)
            x1, y1 = min(w, (bx + bw) * 4 + 4), min(h, (by + bh) * 4 + 4)
            part = area[y0:y1, x0:x1]
            a = cv2.resize(alpha, (qw * 4, qh * 4), interpolation=cv2.INTER_LINEAR)[y0:y1, x0:x1]
            a[have[y0:y1, x0:x1] == 0] = 1.0            # an empty pixel takes the frame whole
            if ok is not None:
                a[~ok[y0:y1, x0:x1]] = 0.0              # but not where the frame has no content
            pixels = frame[y0:y1, x0:x1]
            if gain != 1.0:
                pixels = cv2.convertScaleAbs(pixels, alpha=gain)
            # Mix the frame into the content with the weight "a". Only the pixels with a weight
            # are written, so content that takes nothing from the frame stays as it is, bit for bit.
            mixed = cv2.blendLinear(pixels, part, a, 1.0 - a)
            cv2.copyTo(mixed, (a > 0.004).astype(np.uint8), part)
            cv2.copyTo(pixels, (a >= 0.996).astype(np.uint8), part)
        if ok is None:
            have[:] = 255
        else:
            have[ok] = 255
        took = cv2.resize(alpha, new.shape[::-1], interpolation=cv2.INTER_AREA) > 0.5
        old[:] = np.where((took | (old <= 0)) & real, new, old)
        self.still = 0
        return ratio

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
            self.cell = max(1, round(w / SMALL))
            self.key_small = self.prev_small = self.last_small = self.small(frame)
            self.window = cv2.createHanningWindow(self.key_small.shape[::-1], cv2.CV_32F)
            # The paste weight: the distance to the nearest edge, as a part of the feather width.
            fx = np.minimum(np.arange(w), np.arange(w)[::-1]) / max(1.0, w * FEATHER)
            fy = np.minimum(np.arange(h), np.arange(h)[::-1]) / max(1.0, h * FEATHER)
            self.weight = np.clip(np.minimum.outer(fy, fx), 0, 1).astype(np.float32)
            self.inner = cv2.resize(self.weight, (-(-w // self.cell), -(-h // self.cell)),
                                    interpolation=cv2.INTER_AREA) > 0.5
            self.canvas, self.mask = frame.copy(), np.full((h, w), 255, np.uint8)
            self.sharp = np.zeros(self.cells(w, h), np.float32)
            first = self.sharpness(frame)
            self.focus = float(first.mean())
            self.sharp[:first.shape[0], :first.shape[1]] = first
            self.box = (0, 0, w, h)
            found, s = self.details(frame)
            self.keep(found, np.float32([[1, 0, 0], [0, 1, 0]]), s)
            self.remember(frame, found, np.float32([[1, 0, 0], [0, 1, 0]]), s)
            self.pieces, self.state = 1, ADDED
            return self.state
        if frame.shape[1::-1] != self.size:
            raise ValueError("all frames of a mosaic must have one size")
        small = self.small(frame)
        w, h = self.size
        # How the part moves and how the focus behaves, from this frame and the one before it.
        focus = float(self.sharpness(frame).mean())
        before = self.last_small
        step = self.locate(before, small)
        self.speed = None if step is None else math.hypot(*step) / w
        calm = step is not None and abs(focus - self.focus) <= FOCUS_STEADY * max(focus, self.focus)
        self.steady = self.steady + 1 if calm else 0
        self.rest = self.rest + 1 if calm and self.speed <= REST else 0
        self.last_small, self.focus = small, focus
        # The estimated position: from the key frame, else from the frame before this one, else from the mosaic.
        # The frame can be turned against the mosaic, so its move is turned too: see "lin".
        pos = by_prev = None
        if self.lost < LOST_AFTER:
            shift = step if self.prev_small is before else self.locate(self.prev_small, small)
            if shift is not None:
                dx, dy = self.lin @ shift
                by_prev = round(self.prev_pos[0] + dx), round(self.prev_pos[1] + dy)
        shift = self.locate(self.key_small, small)
        if shift is not None:
            dx, dy = self.lin @ shift
            pos = round(self.key_pos[0] + dx), round(self.key_pos[1] + dy)
            # The key frame gives no drift, but it can be far away. On a pattern that repeats,
            # a far key frame can fit one square off. The frame before this one is near, so
            # it decides when the two do not agree.
            if by_prev is not None and max(abs(pos[0] - by_prev[0]), abs(pos[1] - by_prev[1])) > w * AGREE:
                pos = by_prev
        elif by_prev is not None:
            pos = by_prev
        elif self.lost < LOST_AFTER:
            pass
        elif calm and self.lost % RETRY == 0:
            # Lost: search the whole mosaic. That costs time, so not for each frame, and not
            # for a frame that moves or is out of focus.
            pos = self.again(frame, small)
        if pos is None:
            self.lost += 1
            # One bad frame (shake, blur) is normal. The user hears about it only when it lasts.
            # When the search of the mosaic found the place but refused the turn or the size,
            # the user must hear that cause: "lost" would send him to a place where he is already.
            refused, self.turned = self.turned, None
            self.cause = refused or (self.cause if self.lost % RETRY else None)
            self.state = (self.cause or LOST) if self.lost >= LOST_AFTER else OK
            return self.state
        self.lost, self.cause = 0, None
        self.pos, self.state = pos, OK
        self.prev_small, self.prev_pos = small, pos
        self.still += 1
        x, y = pos
        moved = abs(x - self.key_pos[0]) >= w * STEP or abs(y - self.key_pos[1]) >= h * STEP
        if not moved and self.still < IMPROVE_EVERY:
            return self.state
        # A piece is due. From here on, each "return" before paste() leaves a hole, not a wrong piece.
        if step is None or self.speed > FAST:
            self.state = TOO_FAST if moved else OK
            return self.state
        # A soft frame waits for the focus. But when the view has been at rest for a long
        # time, the focus will not get better: then a soft piece is better than a hole, and
        # paste() does not let it replace sharper content.
        if self.steady < SETTLE or (moved and self.rest < PATIENCE and self.soft(frame, x, y) < SHARP_ENOUGH):
            self.state = FOCUS if moved else OK
            return self.state
        if self.wait:
            self.wait -= 1
            self.state = (self.turned or UNSURE) if moved else OK
            return self.state
        # A view that does not move: look for a sharper picture of it. The check of the details
        # costs time, so it runs only when a part of the frame is sharper than the content.
        if not moved and self.sharper_part(frame, x, y) < IMPROVE_AREA:
            self.still = 0
            return self.state
        got = self.fix(frame, x, y)
        if got is None:
            self.still = 0
            if moved:
                self.wait = RETRY               # a view at rest must not delay the next piece
                self.unsure += 1
                self.state = self.turned or UNSURE
                # The estimate can be far off after a fast move. Then look on the whole mosaic.
                if self.unsure >= FIND_AFTER and not self.turned:
                    self.unsure = 0
                    pos = self.again(frame, small, near=(x, y))
                    if pos is not None:
                        self.pos, self.state = pos, OK
                        self.prev_small, self.prev_pos = self.key_small, pos
            return self.state
        x, y, straight, valid = got
        self.unsure = 0
        if not moved:
            # The details gave the exact position of this view. The tracked position is an
            # estimate that drifts by some pixels with each frame: correct it here.
            self.pos = self.prev_pos = (x, y)
        if not self.room(x, y):
            self.state = FULL
            return FULL
        ratio = self.paste(straight, x, y, only_better=not moved, valid=valid)
        # After a replacement the view waits longer for the next check. Each check stops the
        # live picture for a moment, and the same place seldom gets sharper two times at once.
        # A check that replaced nothing does not wait longer: the autofocus can still be on
        # its way, and the next frames can be the sharp ones.
        self.still = 0 if moved or ratio is None else -PAUSE
        if ratio is None:
            return self.state
        self.remember(frame, *self.fresh)
        b = self.box
        self.box = (min(b[0], x), min(b[1], y), max(b[2], x + w), max(b[3], y + h))
        if moved:
            # The key frame is the frame as the camera gave it: the next frames are turned like it.
            self.key_pos, self.key_small = (x, y), small
            self.prev_pos, self.prev_small = self.key_pos, self.key_small
            self.pos = (x, y)
            self.pieces += 1
            self.keep(*self.fresh)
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

    def nearly_full(self):
        """Return True when the mosaic has used most of its largest size. The app then warns the user."""
        return self.canvas is not None and self.canvas.shape[0] * self.canvas.shape[1] >= self.max_pixels * NEAR_FULL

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

    def finish(self, progress=None):
        """Line up all pieces and return the final picture. The Stitcher takes no frames after this.

        progress  an optional function that gets the part of the work that is done, 0 to 1.
        The pieces are drawn again only when they were off by more than LINE_UP_FROM of the
        width and the line-up made that better. Else the picture is the live mosaic, as
        result() gives it. This takes some seconds, so do not call it on the UI thread.
        """
        if self.placed is None or len(self.placed) < 3:
            return self.result()
        pairs = _Bytes(self.pairs, hasattr(cv2, "SIFT_create"))
        moves, before, after = lineup.line_up(self.placed, self.size, pairs,
                                              progress and (lambda v: progress(v * 0.6)))
        self.off = before, after
        if after >= before or before < self.size[0] * LINE_UP_FROM:
            return self.result()
        for piece, move in zip(self.placed, moves):
            piece.move = move
        again = self.draw(progress and (lambda v: progress(0.6 + v * 0.4)))
        return self.result() if again is None else again.result()

    def draw(self, progress=None):
        """Paste all kept pieces at their moves into a new mosaic. Return that Stitcher, or None when it is too large.

        The pieces go in by the same rules as in the live picture: see paste().
        """
        w, h = self.size
        new = Stitcher(int(self.max_pixels * 1.25))              # the corrected picture can be a little larger
        for k, piece in enumerate(self.placed):
            frame = cv2.imdecode(piece.picture, cv2.IMREAD_COLOR)
            if k == 0:
                new.placed = None                                # the copy needs no pieces of its own
                new.add(frame)
                continue
            middle = piece.move @ (w / 2, h / 2, 1)
            x, y = round(middle[0] / middle[2] - w / 2), round(middle[1] / middle[2] - h / 2)
            # The part of the move that is left after the shift by whole pixels.
            around = np.array([[1, 0, -x], [0, 1, -y], [0, 0, 1.0]]) @ piece.move
            frame = cv2.warpPerspective(frame, around, (w, h), flags=cv2.INTER_LINEAR)
            valid = cv2.warpPerspective(np.full((h, w), 255, np.uint8), around, (w, h), flags=cv2.INTER_NEAREST)
            valid = cv2.erode(valid, np.ones((5, 5), np.uint8))
            if not new.room(x, y):
                return None
            new.paste(frame, x, y, valid=valid)
            b = new.box
            new.box = (min(b[0], x), min(b[1], y), max(b[2], x + w), max(b[3], y + h))
            if progress:
                progress((k + 1) / len(self.placed))
        return new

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

    def empty(self, longest=220):
        """Return where the preview picture has no content: an array of True and False, or None.

        The array has the size of the picture that preview() gives for the same "longest".
        True is an area that the microscope did not see: the area around the pieces, or a
        hole between them. A pixel of the preview is many pixels of the mosaic. It counts as
        empty when HOLE of them are empty, so a small hole does not go away in the small copy.
        """
        if self.canvas is None:
            return None
        x, y, w, h = self.bounds
        s = longest / max(w, h)
        gaps = cv2.resize(255 - self.mask[y:y + h, x:x + w], (max(1, round(w * s)), max(1, round(h * s))),
                          interpolation=cv2.INTER_AREA)
        return gaps >= 255 * HOLE


def show_empty(small, empty, step, back, stripe, light, dark):
    """Return the map picture with its empty areas marked. The app shows this picture while stitching runs.

    small   the preview picture of the mosaic (BGR), from Stitcher.preview().
    empty   where that picture has no content, from Stitcher.empty().
    step    a number that goes up with the time. It moves the dashed line by one pixel for each step.
    back, stripe, light, dark   colours as (blue, green, red).
    An empty area is black in the mosaic, and a dark part of the object is also black. So the
    empty areas get diagonal stripes in "back" and "stripe", which no object has. Along each
    edge between content and an empty area runs a line of dashes in "light" and "dark" that
    moves ("marching ants"). One of the two colours is visible on each background. The line
    is one pixel wide and lies on the empty side, so it hides no content.
    A picture without an empty area comes back as it is.
    """
    if not empty.any():
        return small
    out = small.copy()
    ys, xs = np.indices(empty.shape)
    bands = ((xs + ys) // STRIPE) % 2 == 0
    out[empty & bands], out[empty & ~bands] = back, stripe
    # The edge: the empty pixels that touch content. The border of the picture is not an edge.
    near = cv2.dilate((~empty).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    edge = empty & near
    dash = ((xs + ys + int(step)) // ANT) % 2 == 0
    out[edge & dash], out[edge & ~dash] = light, dark
    return out


class _Bytes:
    """The matcher of the Stitcher for descriptions that are kept as bytes. SIFT compares them as numbers."""

    def __init__(self, pairs, numbers):
        """pairs is the real matcher. numbers is True for SIFT, which compares numbers and not bits."""
        self.pairs, self.numbers = pairs, numbers

    def knnMatch(self, a, b, k):
        """Return the k best partners in b for each description in a."""
        if self.numbers:
            a, b = a.astype(np.float32), b.astype(np.float32)
        return self.pairs.knnMatch(a, b, k=k)
