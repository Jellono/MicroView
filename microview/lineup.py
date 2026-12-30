"""The final line-up of stitching: move all pieces together until they fit best.

Author: David Libby

Live stitching (microview/stitch.py) places each new piece against the pieces next to it.
Each piece adds a small error. When the path goes around an area and comes back, the errors
have added up, and the two ends do not fit: a word can be in the picture two times.

This module corrects that when stitching finishes:

1. Links. Each two pieces that overlap are compared by their fine details. A link is a
   list of details that both pieces show.
2. Turn, size and place. All pieces move together until the details of all links fit best.
3. Tilt. A microscope in the hand is never exactly square to the part, so one side of the
   picture is a little larger than the other. When the pieces fit well, each piece may also
   correct a small tilt. On a real run by hand, 98 % of the links were then within 10 pixels.
   With turn, size and place only, that was 24 pixels, and in the live picture 157.
4. After the first solution, pieces can overlap that did not before. So the search for
   links runs ROUNDS times.

A wrong link does not fit the others. It gets less weight, so it cannot pull the pieces.
The first piece does not move. It sets the scale of the picture, and weak rules keep the
other pieces near a pure turn. So a measurement on the picture stays valid.

The places inside this module are parts of the frame width, with (0, 0) in the middle of
the frame. This module has no user interface.
"""
import math

import cv2
import numpy as np

ROUNDS = 3                     # how many times links are searched and the places are solved
DETAILS = 900                  # so many of the strongest details of a piece are compared. More take longer
NEAR = 0.8                     # compare two pieces when their middles are closer than this part of the frame size
LINK_MIN = 15                  # so many details must agree to make a link
LINK_PIXELS = 0.003            # and they agree when they are within this part of the frame width
LINK_KEEP = 60                 # so many details of a link are used. More do not make it better
LINK_RATIO = 0.75              # a detail counts when its best partner is this much better than the second best
LINK_ZOOM = 0.4                # a link that sizes a piece by more than this part against the other is wrong
# The steps of a solution: how many, and from which distance a detail gets less weight, as a part
# of the frame width. The first steps must pull far pieces together, the last ones are exact.
WIDE, CLOSE, EXACT = (4, 0.25), (4, 0.01), (6, 0.004)
# The weak rules. Tested with tools/stitch_sim.py, where the true places are known.
KEEP_SIZE = 0.01               # the size stays near 1. A hand changes its height, so a stronger rule bends the picture
KEEP_SHAPE = 0.5               # a square stays a square,
KEEP_LEVEL = 0.5               # and the tilt stays near 0. Without this rule, many small tilts bend the whole picture

# How the numbers of a piece follow from a turn with a size and a place: see Piece.
TURN_ONLY = np.zeros((8, 4))
TURN_ONLY[[0, 4], 0], TURN_ONLY[1, 1], TURN_ONLY[3, 1], TURN_ONLY[2, 2], TURN_ONLY[5, 3] = 1, -1, 1, 1, 1
WITH_TILT = np.eye(8)


class Piece:
    """One frame that is in the picture.

    picture  the frame as the camera gave it, as the bytes of a JPEG file. That is about 8
             times smaller than the pixels.
    points   the places of its details, in pixels of the frame.
    about    the descriptions of these details, from the finder of the Stitcher.
    move     the 3x3 matrix that takes a point of the frame to the mosaic, in pixels.
    """

    def __init__(self, picture, points, about, move):
        """Keep the parts of a piece. The class text describes them."""
        self.picture, self.points, self.about = picture, points, about
        self.move = np.asarray(move, np.float64)


def from_move(move, w, h):
    """Return the 8 numbers (a b x, c d y, g h) of a move. The solver works with them.

    A point p of the frame goes to (a*px + b*py + x, c*px + d*py + y) / (1 + g*px + h*py).
    """
    inside = np.array([[w, 0, w / 2], [0, w, h / 2], [0, 0, 1.0]])     # from parts of the width to pixels
    m = np.diag([1 / w, 1 / w, 1]) @ move @ inside
    return (m / m[2, 2]).ravel()[:8]


def to_move(x, w, h):
    """Return the 3x3 move in pixels for the 8 numbers. The opposite of from_move()."""
    inside = np.array([[w, 0, w / 2], [0, w, h / 2], [0, 0, 1.0]])
    m = np.diag([w, w, 1]) @ np.append(x, 1.0).reshape(3, 3) @ np.linalg.inv(inside)
    return m / m[2, 2]


def places(x, p):
    """Return the places of the points p of a piece on the mosaic."""
    return (p @ x[:6].reshape(2, 3)[:, :2].T + x[[2, 5]]) / (1 + p @ x[6:])[:, None]


def slopes(x, p):
    """Return how the places change with each of the 8 numbers: two rows for each point."""
    d = (1 + p @ x[6:])[:, None]
    u = places(x, p)
    out = np.zeros((2 * len(p), 8))
    out[0::2, 0:3] = out[1::2, 3:6] = np.hstack([p, np.ones((len(p), 1))]) / d
    out[0::2, 6:], out[1::2, 6:] = -u[:, :1] * p / d, -u[:, 1:] * p / d
    return out


def link(pa, da, pb, db, pairs):
    """Compare two pieces by their points and descriptions. Return (points in a, points in b) that agree, or None."""
    good = [m[0] for m in pairs.knnMatch(da, db, k=2)
            if len(m) == 2 and m[0].distance < LINK_RATIO * m[1].distance]
    if len(good) < LINK_MIN:
        return None
    a, b = pa[[m.queryIdx for m in good]], pb[[m.trainIdx for m in good]]
    move, agree = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=LINK_PIXELS)
    if move is None or int(agree.sum()) < LINK_MIN or abs(math.hypot(move[0, 0], move[1, 0]) - 1.0) > LINK_ZOOM:
        return None
    keep = np.flatnonzero(agree.ravel())
    if len(keep) > LINK_KEEP:                       # take them evenly, not only the strongest: they cover more area
        keep = keep[np.linspace(0, len(keep) - 1, LINK_KEEP).astype(int)]
    return a[keep], b[keep]


def find_links(xs, points, about, high, pairs, links, tried, progress=None):
    """Add the links of all pieces that overlap now to the dict "links". "tried" has the pairs that are done.

    high  the height of a frame as a part of its width.
    """
    todo = [(i, j) for i in range(len(xs)) for j in range(i) if (i, j) not in tried
            and abs(xs[i][2] - xs[j][2]) < NEAR and abs(xs[i][5] - xs[j][5]) < NEAR * high]
    for k, (i, j) in enumerate(todo):
        tried.add((i, j))
        if min(len(points[i]), len(points[j])) >= LINK_MIN:
            got = link(points[i], about[i], points[j], about[j], pairs)
            if got is not None:
                links[i, j] = got
        if progress and k % 20 == 0:
            progress(k / len(todo))


def errors(xs, links):
    """Return for each link how far its details are from each other on the mosaic: the median."""
    return np.array([np.median(np.linalg.norm(places(xs[i], a) - places(xs[j], b), axis=1))
                     for (i, j), (a, b) in links.items()])


def size_of(x):
    """Return (size, grow): the size of a piece, and how the logarithm of the size changes with each number."""
    c, s = (x[0] + x[4]) / 2, (x[3] - x[1]) / 2
    grow = np.zeros(8)
    grow[[0, 4, 3, 1]] = np.array([c, c, s, -s]) / (2 * (c * c + s * s))
    return math.hypot(c, s), grow


def rules(x):
    """Return the weak rules for one piece as (rows, values): keep the size, the square shape and the level."""
    size, grow = size_of(x)
    rows = np.zeros((5, 8))
    rows[0] = grow * size
    rows[1, [0, 4]] = 1, -1
    rows[2, [1, 3]] = 1, 1
    rows[3, 6] = rows[4, 7] = 1
    weights = np.array([KEEP_SIZE, KEEP_SHAPE, KEEP_SHAPE, KEEP_LEVEL, KEEP_LEVEL])
    return rows * weights[:, None], np.array([size - 1, x[0] - x[4], x[1] + x[3], x[6], x[7]]) * weights


def solve(xs, links, free, steps, soft):
    """Move all pieces except the first until the details of all links fit best. Return the new numbers.

    free   TURN_ONLY or WITH_TILT: what a piece can do.
    steps  how many times the solution is repeated. Each time a detail that is far off counts less.
    soft   the distance from which a detail counts less, as a part of the frame width.
    This is the Gauss-Newton method for the sum of all squared distances. A distance is
    measured against the size of its two pieces. Without that, the pieces get smaller and
    smaller, because a small picture has small distances.
    """
    n, k = len(xs), free.shape[1]
    for _ in range(steps):
        normal, right = np.zeros((k * n, k * n)), np.zeros(k * n)
        sizes = [size_of(x) for x in xs]
        for (i, j), (a, b) in links.items():
            (size_a, grow_a), (size_b, grow_b) = sizes[i], sizes[j]
            size = math.sqrt(size_a * size_b)
            off = (places(xs[i], a) - places(xs[j], b)) / size
            weight = np.repeat(1 / (1 + (off * off).sum(axis=1) / soft ** 2), 2)[:, None]
            si, sj = slice(k * i, k * i + k), slice(k * j, k * j + k)
            half = off.reshape(-1, 1) / 2           # how the distance changes when a piece grows
            ja = (slopes(xs[i], a) / size - half * grow_a) @ free
            jb = (-slopes(xs[j], b) / size - half * grow_b) @ free
            wa, wb = ja * weight, jb * weight
            normal[si, si] += wa.T @ ja
            normal[sj, sj] += wb.T @ jb
            cross = wa.T @ jb
            normal[si, sj] += cross
            normal[sj, si] += cross.T
            right[si] += wa.T @ off.ravel()
            right[sj] += wb.T @ off.ravel()
        for i in range(n):
            rows, values = rules(xs[i])
            rows, at = rows @ free, slice(k * i, k * i + k)
            normal[at, at] += rows.T @ rows
            right[at] += rows.T @ values
        normal[np.diag_indices(k * n)] += 1e-9
        change = np.zeros(k * n)
        change[k:] = -np.linalg.solve(normal[k:, k:], right[k:])
        xs = xs + change.reshape(n, k) @ free.T
    return xs


def hold_loose(xs, links, high):
    """Return the links with an extra one for each piece that no link connects with the first piece.

    The extra link holds the piece at its place against the piece before it, so it moves with it.
    """
    near = {i: [] for i in range(len(xs))}
    for i, j in links:
        near[i].append(j)
        near[j].append(i)
    seen, todo = {0}, [0]
    while todo:
        for k in near[todo.pop()]:
            if k not in seen:
                seen.add(k)
                todo.append(k)
    out = dict(links)
    corners = np.array([[-0.5, -high / 2], [0.5, -high / 2], [-0.5, high / 2], [0.5, high / 2]])
    for k in range(1, len(xs)):
        if k not in seen:
            # the corners of piece k, as points of the piece before it
            m = np.linalg.inv(np.append(xs[k - 1], 1.0).reshape(3, 3)) @ np.append(xs[k], 1.0).reshape(3, 3)
            q = np.hstack([corners, np.ones((4, 1))]) @ m.T
            out[k, k - 1] = corners, q[:, :2] / q[:, 2:]
    return out


def line_up(pieces, size, pairs, progress=None):
    """Find the moves with which all pieces fit best. Return (moves, error before, error after).

    pieces    the list of Piece. It is not changed.
    size      (width, height) of a frame.
    pairs     a matcher for the descriptions, with the function knnMatch(a, b, k).
    progress  an optional function that gets the part of the work that is done, 0 to 1.
    The error is the distance that 98 % of the links stay below, in pixels. Only a few links
    connect the two ends of a path, so a mean would not show that they do not fit. When nothing can be
    improved, the moves are the old ones and the two errors are equal.
    """
    w, h = size
    old = [p.move for p in pieces]
    points = [((p.points - (w / 2, h / 2)) / w)[:DETAILS] for p in pieces]
    about = [None if p.about is None else p.about[:DETAILS] for p in pieces]
    first = xs = np.array([from_move(m, w, h) for m in old])
    links, tried = {}, set()
    for turn in range(ROUNDS):
        known = len(links)
        # Nearly all links are found in the first round, so it gets most of the progress.
        begin, part = ((0.0, 0.7), (0.7, 0.15), (0.85, 0.15))[min(turn, 2)]
        find_links(xs, points, about, h / w, pairs, links, tried,
                   progress and (lambda v, begin=begin, part=part: progress(begin + v * part)))
        if not links:
            return old, 0.0, 0.0
        if turn and len(links) == known:
            break
        held = hold_loose(xs, links, h / w)
        if turn == 0:
            xs = solve(xs, held, TURN_ONLY, *WIDE)
        xs = solve(xs, held, TURN_ONLY, *CLOSE)
    xs = solve(xs, hold_loose(xs, links, h / w), WITH_TILT, *EXACT)
    before, after = (float(np.percentile(errors(x, links), 98)) * w for x in (first, xs))
    if not after < before:
        return old, before, before
    return [to_move(x, w, h) for x in xs], before, after
