"""Simulate a microscope that a user holds in the hand, and measure how well stitching handles it.

    python tools/stitch_sim.py                 run all cases and print one line for each
    python tools/stitch_sim.py hand rough      run only these cases
    python tools/stitch_sim.py --out FOLDER    also save the stitched picture of each case there
    python tools/stitch_sim.py --seed 7        another run of the same cases
    python tools/stitch_sim.py --picture FILE  use a picture of your own as the object

The tool reads no camera. It writes only to the folder of --out.

How it works. One large picture is the object. A path gives the place of the view for each
frame: the view moves to a point, rests there, and moves on, as a user does. To this the
tool adds what a hand and a camera do:

    shake      the view jumps by some pixels from frame to frame
    turn       the view turns slowly, to the left and to the right
    height     the view gets slowly larger and smaller
    autofocus  the picture is soft while the view moves and for some frames after it
    noise      each pixel has a small error, and the brightness changes a little

For each frame the tool knows the true place, turn and size. So it can measure what a recorded
run of a real microscope cannot give: the error of each piece in pixels.

What a line of the report says:

    cover   the part of the area that the path saw, and that is in the stitched picture
    pieces  the number of pieces
    error   how far a piece is from its true place, in pixels: the median and the largest
    sharp   the sharpness of the stitched picture, as a part of the sharpness of the object
    differ  how much a pixel of the stitched picture differs from the object, in grey steps of 255
    fit     how far two pieces that overlap are off against each other, in pixels: the worst
            two, in the live picture and after the line-up at the end (Stitcher.finish). A
            large value means that something is in the picture two times
    place   how far the worst piece is from its true place, before and after the line-up. A
            large value means that a measurement over a long distance is wrong
    lost    the part of the frames in which the position was lost
    ms      the time for one frame: the mean, and the value that 9 of 10 frames stay below

A fixed seed gives the same frames each time. So two versions of microview/stitch.py can be
compared: run the tool in each working folder.

Author: David Libby
"""
import argparse
import math
import sys
import time
from collections import Counter, namedtuple
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from microview import stitch  # noqa: E402

SIZE = (640, 480)              # the frame of the simulated camera: width, height
SCENE = (2600, 1900)           # the object: width, height
SPEED = 11                     # the view moves so many pixels for each frame
REST = 22                      # and rests so many frames at each point of the path

# The true state of one frame. (x, y) is the top left corner of the view on the object when
# it is not turned. The view turns and changes its size around its middle.
# "tilt" is how much larger one side of the picture is, in x and in y: 0.02 is 2 % for a frame width.
Truth = namedtuple("Truth", "x y turn zoom blur gain moving tilt", defaults=((0.0, 0.0),))

# A hand: how strong each effect is.
#   shake   pixels, the usual jump from frame to frame
#   turn    degrees, the largest turn to each side
#   zoom    the largest change of size, 0.05 is 5 %
#   soft    how soft the picture is just after a move: the width of the blur in pixels
#   settle  the number of frames until the autofocus is sharp again
#   noise   the error of a pixel, in grey steps
#   tilt    the largest tilt: see Truth
Hand = namedtuple("Hand", "shake turn zoom soft settle noise tilt", defaults=(0.0,))

# The path of the case "loop": around an area and back to its start, so the two ends must fit.
LOOP = [(150, 150), (1500, 150), (1500, 900), (150, 900), (150, 250)]

# The path of all other cases: three rows over the object, like a user who scans an area.
ROWS = [(150, 150), (1700, 150), (1700, 600), (150, 600), (150, 1050), (1700, 1050)]

CASES = {
    "stand": (Hand(0.0, 0.0, 0.0, 0.0, 1, 0.0), "On a stand: no shake, no turn, a perfect focus"),
    "steady": (Hand(1.0, 2.0, 0.02, 1.5, 6, 2.0), "A steady hand"),
    "hand": (Hand(2.5, 7.0, 0.06, 2.5, 10, 3.0), "A normal hand: turns of 7 degrees, 6 % change of height"),
    "rough": (Hand(5.0, 15.0, 0.12, 3.5, 14, 4.0), "A rough hand: turns of 15 degrees, 12 % change of height"),
    "focus": (Hand(1.0, 2.0, 0.02, 5.0, 30, 2.0), "A slow autofocus: soft for 30 frames after each move"),
    "loop": (Hand(2.5, 7.0, 0.06, 2.5, 10, 3.0, 0.03),
             "A normal hand with a tilt of 3 %, around an area and back to its start"),
}


def scene(width=SCENE[0], height=SCENE[1], seed=3):
    """Return a picture with detail at many sizes and no repeats, like a real surface."""
    rng = np.random.default_rng(seed)
    img = np.zeros((height, width, 3), np.float32)
    for size in (6, 20, 70, 240):
        layer = rng.random((height // size + 2, width // size + 2, 3)).astype(np.float32)
        img += cv2.resize(layer, (width, height), interpolation=cv2.INTER_CUBIC)
    for _ in range(900):
        centre = (int(rng.integers(0, width)), int(rng.integers(0, height)))
        cv2.circle(img, centre, int(rng.integers(3, 16)), tuple(float(v) for v in rng.random(3) * 4), -1)
    for _ in range(120):
        a = (int(rng.integers(0, width)), int(rng.integers(0, height)))
        b = (a[0] + int(rng.integers(-300, 300)), a[1] + int(rng.integers(-300, 300)))
        cv2.line(img, a, b, tuple(float(v) for v in rng.random(3) * 4), int(rng.integers(1, 4)))
    return cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


def wander(rng, count, limit, pace):
    """Return "count" values that drift slowly between -limit and +limit. The first value is 0.

    pace  the usual step from one value to the next, as a part of the limit.
    """
    out, v, speed = np.zeros(count), 0.0, 0.0
    for i in range(1, count):
        speed = 0.9 * speed + rng.normal(0, pace * limit)
        v += speed
        if abs(v) > limit:                  # turn back at the limit, as a hand does
            v, speed = math.copysign(limit, v), -speed * 0.5
        out[i] = v
    return out


def path(points, hand, seed=0, speed=SPEED, rest=REST):
    """Return the list of Truth for a run by hand along the corner points.

    The view rests at the first point, moves to each next point in steps of "speed" pixels,
    and rests "rest" frames after each third of a view, as a user who waits for the hint.
    The first frame has no turn, the true size and a sharp picture: it sets the scale.
    """
    rng = np.random.default_rng(seed)
    place, moving = [], []
    x, y = points[0]
    place += [(x, y)] * rest
    moving += [False] * rest
    hop = SIZE[0] // 3
    for tx, ty in points[1:]:
        gone = 0
        while (x, y) != (tx, ty):
            x += max(-speed, min(speed, tx - x))
            y += max(-speed, min(speed, ty - y))
            place.append((x, y))
            moving.append(True)
            gone += speed
            if gone >= hop or (x, y) == (tx, ty):
                gone = 0
                place += [(x, y)] * rest
                moving += [False] * rest
    n = len(place)
    turn = wander(rng, n, hand.turn, 0.004)
    zoom = wander(rng, n, hand.zoom, 0.004)
    # The tilt comes after the other values, so a hand without tilt gives the same run as before.
    tilt = np.stack([wander(rng, n, hand.tilt, 0.004) for _ in range(2)], 1) if hand.tilt else np.zeros((n, 2))
    truth, since = [], hand.settle
    for i, ((px, py), move) in enumerate(zip(place, moving)):
        since = 0 if move else since + 1
        # The autofocus: soft while the view moves, then sharper with each frame at rest.
        blur = hand.soft * max(0.0, 1.0 - since / max(1, hand.settle))
        jump = rng.normal(0, hand.shake, 2) * (1.0 if move else 0.35) if i else (0.0, 0.0)
        gain = 1.0 + (rng.normal(0, 0.01) if hand.noise else 0.0)
        truth.append(Truth(px + float(jump[0]), py + float(jump[1]), float(turn[i]), 1.0 + float(zoom[i]),
                           blur, gain, move, (float(tilt[i, 0]), float(tilt[i, 1]))))
    return truth


def view(t):
    """Return the 3x3 matrix that takes a point of the object to the camera frame for the true state "t"."""
    w, h = SIZE
    m = np.eye(3)
    m[:2] = cv2.getRotationMatrix2D((t.x + w / 2, t.y + h / 2), t.turn, t.zoom)
    m[:2, 2] -= (t.x, t.y)
    if any(t.tilt):
        middle = np.array([[1, 0, w / 2], [0, 1, h / 2], [0, 0, 1.0]])
        lean = np.array([[1, 0, 0], [0, 1, 0], [t.tilt[0] / w, t.tilt[1] / w, 1.0]])
        m = middle @ lean @ np.linalg.inv(middle) @ m
    return m


def frame(big, t, rng=None, noise=0.0):
    """Return the camera frame for the true state "t" of the view on the object "big"."""
    m = view(t)
    if any(t.tilt):
        out = cv2.warpPerspective(big, m, SIZE, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    else:
        out = cv2.warpAffine(big, m[:2], SIZE, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    if t.blur > 0.05:
        out = cv2.GaussianBlur(out, (0, 0), t.blur)
    if noise and rng is not None:
        out = np.clip(out.astype(np.float32) * t.gain + rng.normal(0, noise, out.shape), 0, 255).astype(np.uint8)
    return out


def sharpness(img, where=None):
    """Return the mean strength of the fine detail of a picture, in the area "where" or in all of it."""
    # The noise of the camera is fine detail too. A light blur takes most of it away, so a
    # picture with noise does not count as sharper than the object.
    grey = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), 1.2)
    detail = np.abs(cv2.Laplacian(grey, cv2.CV_32F))
    return float(detail[where].mean() if where is not None else detail.mean())


def piece_errors(st, true):
    """Return (fit, place) for the kept pieces, both in pixels. See the top of this file.

    true  the Truth of each kept piece. A distance is the mean of five points of the frame,
          so a wrong turn, size or tilt counts too.
    """
    w, h = SIZE
    points = np.float64([[w / 2, h / 2], [w * 0.1, h * 0.1],
                         [w * 0.9, h * 0.1], [w * 0.1, h * 0.9], [w * 0.9, h * 0.9]])
    start = np.array([[1, 0, -true[0].x], [0, 1, -true[0].y], [0, 0, 1.0]])
    real = [start @ np.linalg.inv(view(t)) for t in true]
    found = [p.move for p in st.placed]

    def off(a, b):
        """Return how far the five points are apart after the moves a and b."""
        return float(np.linalg.norm(cv2.perspectiveTransform(points[None], a)[0]
                                    - cv2.perspectiveTransform(points[None], b)[0], axis=1).mean())
    place = max(off(a, b) for a, b in zip(found, real))
    fit = max((off(np.linalg.inv(found[j]) @ found[i], np.linalg.inv(real[j]) @ real[i])
               for i in range(len(true)) for j in range(i)
               if abs(true[i].x - true[j].x) < w * 0.7 and abs(true[i].y - true[j].y) < h * 0.7), default=0.0)
    return fit, place


def simulate(big, truth, hand, seed=0, make=stitch.Stitcher):
    """Give the frames of a run to a Stitcher. Return (report, stitched picture).

    big    the object.
    truth  from path().
    make   makes the Stitcher. A test can give another one.
    The report is a dict: frames, pieces, cover, error_median, error_max, fit, place
    (each is a pair: before and after the line-up), sharp, differ, lost, ms_mean, ms_90 and states
    (how often each state came).
    """
    rng = np.random.default_rng(seed + 1)
    w, h = SIZE
    st = make()
    states, times, errors, pieces, true = Counter(), [], [], 0, []
    x0, y0 = truth[0].x, truth[0].y
    for t in truth:
        picture = frame(big, t, rng, hand.noise)
        start = time.perf_counter()
        state = st.add(picture)
        times.append((time.perf_counter() - start) * 1000)
        states[state] += 1
        if len(st.placed) > len(true):
            true.append(t)                  # this frame is a kept piece
        if st.pieces > pieces:
            # A new piece. Its place in the mosaic is st.pos, and the mosaic starts at the first view.
            pieces = st.pieces
            errors.append(math.hypot(st.pos[0] - (t.x - x0), st.pos[1] - (t.y - y0)))
    # The live picture is measured first. Then the line-up moves the pieces.
    live = piece_errors(st, true)
    out = st.result()
    st.finish()
    final = piece_errors(st, true)
    bx, by, bw, bh = st.bounds
    mask = st.mask[by:by + bh, bx:bx + bw] > 0
    # The area that the path saw, in the pixels of the stitched picture.
    seen = np.zeros((bh, bw), np.uint8)
    for t in truth:
        cx = t.x - x0 + st.origin[0] - bx + w / 2
        cy = t.y - y0 + st.origin[1] - by + h / 2
        box = cv2.boxPoints(((cx, cy), (w / t.zoom, h / t.zoom), -t.turn))
        cv2.fillConvexPoly(seen, np.round(box).astype(np.int32), 255)
    seen = seen > 0
    cover = float((mask & seen).sum() / max(1, seen.sum()))
    # The object at the place of the stitched picture, for the sharpness.
    sx, sy = round(x0) - st.origin[0] + bx, round(y0) - st.origin[1] + by
    source = np.zeros_like(out)
    ax, ay = max(0, sx), max(0, sy)
    part = big[ay:sy + bh, ax:sx + bw]
    source[ay - sy:ay - sy + part.shape[0], ax - sx:ax - sx + part.shape[1]] = part
    inside = cv2.erode(mask.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    sharp = sharpness(out, inside) / max(1e-6, sharpness(source, inside)) if inside.any() else 0.0
    differ = float(np.abs(out.astype(np.int16) - source)[inside].mean()) if inside.any() else 0.0
    times.sort()
    report = dict(frames=len(truth), pieces=st.pieces, cover=cover,
                  error_median=float(np.median(errors)) if errors else 0.0,
                  error_max=float(max(errors)) if errors else 0.0,
                  fit=(live[0], final[0]), place=(live[1], final[1]), sharp=sharp, differ=differ,
                  lost=states[stitch.LOST] / len(truth), ms_mean=sum(times) / len(times),
                  ms_90=times[int(len(times) * 0.9)], states=dict(states))
    return report, out


def line(name, r):
    """Return the report of one case as one line of text."""
    return (f"{name:7} cover {r['cover'] * 100:5.1f} %  pieces {r['pieces']:3}  "
            f"error {r['error_median']:5.1f} px, largest {r['error_max']:6.1f} px  sharp {r['sharp'] * 100:5.1f} %  "
            f"fit {r['fit'][0]:4.1f} -> {r['fit'][1]:4.1f} px  place {r['place'][0]:4.1f} -> {r['place'][1]:4.1f} px  "
            f"differ {r['differ']:4.1f}  "
            f"lost {r['lost'] * 100:4.1f} %  ms {r['ms_mean']:5.1f}, 9 of 10 below {r['ms_90']:5.1f}")


def main(argv=None):
    """Run the cases that the command line names. Return 0."""
    parser = argparse.ArgumentParser(description="Simulate a microscope in the hand and measure stitching.")
    parser.add_argument("cases", nargs="*", help="the cases to run: " + ", ".join(CASES) + ". None: all")
    parser.add_argument("--seed", type=int, default=0, help="another number gives another run")
    parser.add_argument("--out", help="save the stitched picture of each case in this folder")
    parser.add_argument("--picture", help="a picture file to use as the object")
    args = parser.parse_args(argv)
    for name in args.cases:
        if name not in CASES:
            parser.error(f"no case with the name {name}")
    big = scene()
    if args.picture:
        big = cv2.imread(args.picture)
        if big is None or big.shape[1] < SCENE[0] or big.shape[0] < SCENE[1]:
            parser.error(f"the picture must be a file of at least {SCENE[0]} x {SCENE[1]} pixels")
    if args.out:
        Path(args.out).mkdir(parents=True, exist_ok=True)
    for name in args.cases or CASES:
        hand, about = CASES[name]
        report, out = simulate(big, path(LOOP if name == "loop" else ROWS, hand, args.seed), hand, args.seed)
        print(line(name, report), "|", about)
        if args.out:
            cv2.imwrite(str(Path(args.out) / f"{name}.png"), out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
