"""Tests for the labels of outlines: they are on their object, and they do not cover each other.

Author: David Libby
"""
import math
import time

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from microview import analysis, app  # noqa: E402  (must come after the check for OpenCV)

L_SHAPE = ((0, 0), (9, 0), (9, 991), (1000, 991), (1000, 1000), (0, 1000))


def inside(pts, p):
    return cv2.pointPolygonTest(np.array(pts, np.float32), p, False) >= 0


def covered(boxes, shifts):
    """Return the pairs of labels that cover each other."""
    b = [(x + dx, y + dy, w, h) for (x, y, w, h), (dx, dy) in zip(boxes, shifts)]
    return [(i, j) for i in range(len(b)) for j in range(i)
            if abs(b[i][0] - b[j][0]) < (b[i][2] + b[j][2]) / 2 and abs(b[i][1] - b[j][1]) < (b[i][3] + b[j][3]) / 2]


@pytest.mark.parametrize("pts", [
    L_SHAPE,
    ((0, 0), (100, 0), (100, 10), (10, 10), (10, 90), (100, 90), (100, 100), (0, 100)),      # a C
    ((0, 0), (2000, 1500), (2000, 1502), (0, 2)),                                             # a thin slope
    ((0, 0), (0.5, 0), (0.5, 3000), (3000, 3000), (3000, 3000.5), (0, 3000.5)),              # thinner than a cell
])
def test_the_label_is_on_the_shape(pts):
    assert inside(pts, app.label_point(tuple((float(x), float(y)) for x, y in pts)))


def test_a_simple_shape_keeps_its_label_in_the_middle():
    assert app.label_point(((0.0, 0.0), (40.0, 0.0), (40.0, 20.0), (0.0, 20.0))) == (20, 10)


def test_an_outline_without_a_size():
    assert app.label_point(((5.0, 5.0),) * 3) == (5, 5)


def test_labels_move_apart_and_the_fixed_label_stays():
    boxes = [(100, 100, 80, 30), (110, 105, 80, 30), (90, 95, 80, 30)]
    shifts = app.place_labels(boxes, [True, False, True])
    assert shifts[1] == (0, 0)
    assert not covered(boxes, shifts)
    assert all(math.hypot(*s) < 200 for s in shifts)


def test_labels_with_enough_space_do_not_move():
    boxes = [(0, 0, 80, 30), (81, 0, 80, 30), (0, 31, 80, 30)]
    assert app.place_labels(boxes, [True] * 3) == [(0, 0)] * 3


def test_a_moved_view_gives_the_same_shifts():
    boxes = [(10.0, 10.0, 80, 30), (20.0, 12.0, 80, 30)]
    moved = [(x + 333.25, y - 71.5, w, h) for x, y, w, h in boxes]
    assert app.place_labels(boxes, [True] * 2) == app.place_labels(moved, [True] * 2)


def test_an_l_shape_with_a_small_object_in_its_corner():
    """The picture from the ticket: the two labels were on top of each other."""
    img = np.full((1080, 1920, 3), 230, np.uint8)
    cv2.rectangle(img, (400, 100), (408, 900), (20, 20, 20), -1)
    cv2.rectangle(img, (400, 892), (1500, 900), (20, 20, 20), -1)
    cv2.rectangle(img, (660, 690), (674, 704), (20, 20, 20), -1)
    outlines, _ = analysis.find_objects(img)
    assert len(outlines) == 2
    texts = [p for o in outlines for p in app.primitives({"type": "Area", "pts": o}, None, "mm") if p[0] == "text"]
    assert all(inside(o, t[1]) for o, t in zip(outlines, texts))
    boxes = [(*t[1], 150, 40) for t in texts]
    assert not covered(boxes, app.place_labels(boxes, [len(t) > 3 for t in texts]))


def test_300_labels_are_placed_fast():
    rng = np.random.default_rng(3)
    boxes = [(float(x), float(y), 90, 34) for x, y in rng.uniform((0, 0), (1900, 1000), (300, 2))]
    app._place_labels.cache_clear()
    t = time.perf_counter()
    app.place_labels(boxes, [True] * 300)
    first = time.perf_counter() - t
    t = time.perf_counter()
    app.place_labels(boxes, [True] * 300)
    assert first < 1 and time.perf_counter() - t < 0.02


def test_a_saved_picture_has_the_moved_labels():
    a = [{"type": "Area", "pts": [(x, 200), (x + 20, 200), (x + 20, 220), (x, 220)]} for x in (300, 310)]
    _, mask = app.render_overlay((800, 600), [("#ffffff", app.primitives(m, None, "mm")) for m in a])
    one = app.render_overlay((800, 600), [("#ffffff", app.primitives(a[0], None, "mm"))])[1]
    assert np.count_nonzero(mask) > 1.6 * np.count_nonzero(one)
