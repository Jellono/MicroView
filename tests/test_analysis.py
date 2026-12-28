"""Tests for the image analysis functions (microview/analysis.py).

Author: David Libby
"""
import math

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from microview import analysis  # noqa: E402


def noisy(img, seed=2, amount=6):
    """Return img with camera noise added."""
    n = np.random.default_rng(seed).integers(-amount, amount + 1, img.shape)
    return np.clip(img.astype(int) + n, 0, 255).astype(np.uint8)


# ---- edge snap
def bar(x0=100.0, x1=260.0):
    """A dark bar from x0 to x1 on a light picture, with soft edges like a real lens gives."""
    img = np.full((200, 400, 3), 210, np.uint8)
    img[:, int(x0):int(x1)] = 40
    return noisy(cv2.GaussianBlur(img, (0, 0), 1.5))


def test_snap_moves_both_ends_onto_the_edges():
    a, b = analysis.snap_distance(bar(), (93, 100), (268, 100))
    assert abs(a[0] - 99.5) < 1.2 and abs(b[0] - 259.5) < 1.2
    assert a[1] == pytest.approx(100, abs=0.01) and b[1] == pytest.approx(100, abs=0.01)


def test_snap_gives_the_same_length_from_different_clicks():
    lengths = [math.dist(*analysis.snap_distance(bar(), (100 + da, 90), (260 + db, 90)))
               for da, db in ((-8, 9), (6, -7), (-3, 2), (10, 10))]
    assert max(lengths) - min(lengths) < 1.0 and abs(np.mean(lengths) - 160) < 1.5


def test_snap_works_on_a_slanted_line():
    img = np.full((300, 300, 3), 200, np.uint8)
    cv2.circle(img, (150, 150), 80, (30, 30, 30), -1, cv2.LINE_AA)
    a, b = analysis.snap_distance(noisy(img), (150 - 62, 150 - 62), (150 + 51, 150 + 51))
    assert abs(math.dist(a, b) - 160) < 2.5                      # the diameter of the disc


def test_snap_leaves_an_end_alone_when_there_is_no_edge():
    flat = noisy(np.full((200, 400, 3), 128, np.uint8))
    assert analysis.snap_distance(flat, (50, 100), (300, 100)) == ((50, 100), (300, 100))
    assert analysis.snap_distance(flat, (50, 100), (50.5, 100)) == ((50, 100), (50.5, 100))


# ---- count objects
def test_find_objects_counts_dark_dots_and_measures_them():
    img = np.full((400, 600, 3), 215, np.uint8)
    centres = [(80, 80, 20), (250, 90, 30), (420, 100, 12), (120, 280, 26), (330, 300, 18), (520, 290, 34)]
    for x, y, r in centres:
        cv2.circle(img, (x, y), r, (35, 35, 35), -1, cv2.LINE_AA)
    img[5:8, 5:8] = 0                                            # a speck of dirt: too small to count
    outlines, bright = analysis.find_objects(noisy(img))
    assert len(outlines) == 6 and not bright
    areas = sorted(cv2.contourArea(np.array(o, np.float32)) for o in outlines)
    want = sorted(math.pi * r * r for _, _, r in centres)
    assert all(abs(a - w) / w < 0.12 for a, w in zip(areas, want))


def test_find_objects_sees_bright_objects_on_a_dark_background():
    img = np.full((300, 300, 3), 30, np.uint8)
    cv2.rectangle(img, (40, 40), (100, 120), (230, 230, 230), -1)
    cv2.rectangle(img, (180, 160), (260, 240), (230, 230, 230), -1)
    outlines, bright = analysis.find_objects(noisy(img))
    assert len(outlines) == 2 and bright


def test_find_objects_keeps_the_area_of_a_long_thin_bar():
    """A long perimeter must not let the two sides collapse into a line."""
    img = np.zeros((200, 1600), np.uint8)
    img[80:111, 50:1551] = 255
    outlines, _ = analysis.find_objects(img)
    assert len(outlines) == 1
    outline = np.array(outlines[0], np.float32)
    assert cv2.contourArea(outline) == pytest.approx(1501 * 31, rel=0.02)
    assert outline.min(axis=0) == pytest.approx((49.5, 79.5), abs=0.5)
    assert outline.max(axis=0) == pytest.approx((1550.5, 110.5), abs=0.5)


def test_find_objects_keeps_a_sloping_bar_simple_to_draw():
    """The outline should follow the bar without keeping every step along the slope."""
    img = np.zeros((500, 1600), np.uint8)
    box = cv2.boxPoints(((800, 250), (1500, 30), 10))
    cv2.fillConvexPoly(img, box.round().astype(np.int32), 255)
    outlines, _ = analysis.find_objects(img)
    assert len(outlines) == 1
    outline = np.array(outlines[0], np.float32)
    assert cv2.contourArea(outline) == pytest.approx(cv2.countNonZero(img), rel=0.02)
    assert len(outline) < 50


@pytest.mark.parametrize("side", [8, 15, 31, 101])
def test_find_objects_gives_the_full_area_of_a_small_square(side):
    """A square corner must move out along both of its sides, or a small square reads too small."""
    img = np.zeros((300, 300), np.uint8)
    img[100:100 + side, 100:100 + side] = 255
    outlines, _ = analysis.find_objects(img)
    assert len(outlines) == 1
    outline = np.array(outlines[0], np.float32)
    assert cv2.contourArea(outline) == pytest.approx(side * side, rel=0.01)
    # The outline is on the outer edges of the pixels, half a pixel from their centres.
    assert outline.min(axis=0) == pytest.approx((99.5, 99.5), abs=0.3)
    assert outline.max(axis=0) == pytest.approx((99.5 + side, 99.5 + side), abs=0.3)


def test_find_objects_keeps_a_steep_bar_simple_to_draw():
    """A bar near the upright has a small step in each row. The outline must not keep them all."""
    img = np.zeros((1300, 600), np.uint8)
    box = cv2.boxPoints(((300, 650), (1100, 31), 80))
    cv2.fillConvexPoly(img, box.round().astype(np.int32), 255)
    outlines, _ = analysis.find_objects(img)
    assert len(outlines) == 1
    outline = np.array(outlines[0], np.float32)
    assert cv2.contourArea(outline) == pytest.approx(cv2.countNonZero(img), rel=0.01)
    assert len(outline) < 50


def test_find_objects_gives_the_pixel_count_of_each_disc():
    """The area of each outline is the number of pixels of its object.

    The blur before the split into dark and bright moves the border of a disc by a few
    pixels, so the permitted difference is 2 %.
    """
    img = np.zeros((300, 700), np.uint8)
    for x, r in ((100, 12), (300, 25), (500, 60)):
        cv2.circle(img, (x, 150), r, 255, -1)
    outlines, _ = analysis.find_objects(img)
    assert len(outlines) == 3
    count, _, stats, _ = cv2.connectedComponentsWithStats(img)
    want = sorted(int(s[cv2.CC_STAT_AREA]) for s in stats[1:])
    areas = sorted(cv2.contourArea(np.array(o, np.float32)) for o in outlines)
    assert areas == pytest.approx(want, rel=0.02)


def test_pixel_count_is_the_number_of_pixels_of_the_object():
    img = np.zeros((200, 300), np.uint8)
    cv2.ellipse(img, (150, 100), (90, 35), 25, 0, 360, 255, -1)
    contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    assert analysis._pixel_count(contours[0]) == cv2.countNonZero(img)


def test_grow_does_not_depend_on_the_direction_of_the_outline():
    """The same corners in the opposite order must move out, not in."""
    square = np.array([(10, 10), (10, 20), (20, 20), (20, 10)], np.float64)
    for pts in (square, square[::-1].copy()):
        out = np.array(analysis._grow(pts, 121.0))
        assert out.min(axis=0) == pytest.approx((9.5, 9.5), abs=0.01)
        assert out.max(axis=0) == pytest.approx((20.5, 20.5), abs=0.01)


def test_grow_refuses_an_outline_that_is_too_far_from_the_object():
    square = np.array([(10, 10), (10, 20), (20, 20), (20, 10)], np.float64)
    assert analysis._grow(square, 200.0) is None                  # needs about 2 pixels: too much
    assert analysis._grow(square, 200.0, strict=False) is not None


def test_find_objects_obeys_the_limit():
    img = np.full((300, 300, 3), 220, np.uint8)
    for x in range(20, 290, 30):
        for y in range(20, 290, 30):
            cv2.circle(img, (x, y), 8, (20, 20, 20), -1)
    assert len(analysis.find_objects(img, max_count=10)[0]) == 10


# ---- lens correction
def grid(size=(640, 480), step=40):
    """A picture of a perfect printed grid."""
    img = np.full((size[1], size[0]), 225, np.uint8)
    for x in range(step // 2, size[0], step):
        cv2.line(img, (x, 0), (x, size[1]), 40, 3)
    for y in range(step // 2, size[1], step):
        cv2.line(img, (0, y), (size[0], y), 40, 3)
    return img


def through_lens(img, k):
    """Return the picture as a lens with the number k shows it."""
    h, w = img.shape[:2]
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    p = analysis.correct_points(np.column_stack([xs.ravel(), ys.ravel()]), (w, h), k)
    return cv2.remap(img, p[:, 0].reshape(h, w), p[:, 1].reshape(h, w), cv2.INTER_LINEAR, borderValue=225)


@pytest.mark.parametrize("k", [0.12, -0.08])
def test_estimate_lens_finds_the_lens_number_from_a_grid(k):
    found = analysis.estimate_lens(noisy(through_lens(grid(), k), amount=4))
    assert found is not None
    got, lines, before, after = found
    assert abs(got - k) < 0.02 and lines >= 8
    assert after < before * 0.6 and after < 1.0


def test_a_perfect_lens_gets_a_number_near_zero():
    got = analysis.estimate_lens(grid())[0]
    assert abs(got) < 0.01


def test_estimate_lens_needs_lines():
    assert analysis.estimate_lens(noisy(np.full((480, 640), 128, np.uint8))) is None


def test_lens_maps_make_the_bent_lines_straight_again():
    k = 0.15
    bent = through_lens(grid(), k)
    mx, my = analysis.lens_maps((640, 480), k)
    fixed = cv2.remap(bent, mx, my, cv2.INTER_LINEAR, borderValue=225)
    middle = (slice(60, 420), slice(80, 560))                    # the edge of the picture has no source data
    assert np.abs(fixed[middle].astype(int) - grid()[middle]).mean() < 6
    assert np.abs(bent[middle].astype(int) - grid()[middle]).mean() > 20
    # Number 0 changes nothing.
    mx, my = analysis.lens_maps((640, 480), 0.0)
    assert np.abs(mx[100, 200] - 200) < 1e-3 and np.abs(my[100, 200] - 100) < 1e-3


# ---- height map
def test_height_picture_shows_low_as_blue_and_high_as_red():
    depth = np.zeros((120, 200), np.uint8)
    depth[:, 100:] = 9
    pic = analysis.height_picture(depth, 10)
    low, high = pic[60, 20], pic[60, 180]                        # BGR
    assert pic.shape == (120, 200, 3)
    assert low[0] > low[2] and high[2] > high[0]


# ---- codes
def test_read_code_reads_a_qr_code_in_a_photo():
    code = cv2.QRCodeEncoder.create().encode("PART-00417")
    code = cv2.resize(code, None, fx=7, fy=7, interpolation=cv2.INTER_NEAREST)
    photo = np.full((420, 560), 190, np.uint8)
    photo[100:100 + code.shape[0], 180:180 + code.shape[1]] = code
    photo = cv2.cvtColor(photo, cv2.COLOR_GRAY2BGR)
    assert analysis.read_code(noisy(photo, amount=4)) == "PART-00417"


def test_read_code_returns_no_text_for_a_picture_without_code():
    assert analysis.read_code(noisy(np.full((200, 300, 3), 128, np.uint8))) == ""


# ---- difference
def board(missing=False):
    """A simple board with four parts. One part can be missing."""
    img = np.full((300, 400, 3), (60, 110, 50), np.uint8)
    for i, (x, y) in enumerate(((60, 60), (240, 60), (60, 190), (240, 190))):
        if not (missing and i == 3):
            cv2.rectangle(img, (x, y), (x + 90, y + 50), (30, 30, 30), -1)
    return img


def test_difference_is_near_zero_for_the_same_part():
    pct, mask = analysis.difference(noisy(board(), seed=1), noisy(board(), seed=2))
    assert pct < 0.2 and mask.shape[1] == 320


def test_difference_finds_a_missing_part_and_highlight_marks_it():
    good, bad = noisy(board(), seed=1), noisy(board(missing=True), seed=2)
    pct, _ = analysis.difference(bad, good)
    assert 2.5 < pct < 5.5                                       # the part is 90 x 50 of 400 x 300 = 3.75 %
    marked = analysis.highlight(bad, good)
    assert marked.shape == bad.shape
    assert marked[215, 285, 2] > 150 and marked[215, 285, 2] > marked[215, 285, 1] + 60     # red where the part was
    assert np.abs(marked[85, 105].astype(int) - bad[85, 105]).max() < 3                    # unchanged elsewhere


# ---- PDF report
def test_pdf_report_writes_one_page_for_each_six_parts(tmp_path):
    from PIL import Image
    Image.new("RGB", (320, 180), "#335577").save(tmp_path / "a.png")
    rows = [dict(time=f"2026-01-0{i % 9 + 1} 10:00:00", part=f"Part {i}", result=("PASS", "FAIL", "CHECK")[i % 3],
                 notes="A long note about this part. " * (i % 4), picture="a.png" if i % 2 else "missing.png")
            for i in range(14)]
    out = tmp_path / "report.pdf"
    assert analysis.pdf_report(rows, tmp_path, out) == 3
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 20_000
    assert data.count(b"/Type /Page") - data.count(b"/Type /Pages") == 3


def test_pdf_report_with_no_rows_still_gives_a_page(tmp_path):
    assert analysis.pdf_report([], tmp_path, tmp_path / "empty.pdf") == 1
