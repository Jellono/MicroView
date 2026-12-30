"""Tests for the comparison with a reference: the position of the part, the areas, and the engine.

Author: David Libby
"""
import math

import pytest

cv2 = pytest.importorskip("cv2")
import numpy as np  # noqa: E402

from microview import align, analysis, app  # noqa: E402  (must come after the check for OpenCV)

W, H = 960, 540
R5 = (430, 250, 500, 280)                 # the small part that can be missing


def board(missing=False):
    """A drawn circuit board: pads, traces and parts at places that do not repeat."""
    rng = np.random.default_rng(7)
    img = np.full((H, W, 3), (70, 90, 40), np.uint8)
    for _ in range(45):
        x, y, w, h = (int(v) for v in rng.integers((0, 0, 12, 8), (W, H, 90, 50)))
        if x + w > 400 and x < 530 and y + h > 220 and y < 310:
            continue                      # keep the space around R5 free
        cv2.rectangle(img, (x, y), (x + w, y + h), tuple(int(v) for v in rng.integers(20, 235, 3)), -1)
    for _ in range(12):
        a, b = rng.integers((0, 0), (W, 200), (2, 2))
        cv2.line(img, tuple(map(int, a)), tuple(map(int, b)), (60, 170, 200), 3)
    if not missing:
        cv2.rectangle(img, R5[:2], R5[2:], (225, 225, 225), -1)
    return cv2.GaussianBlur(img, (3, 3), 0)


def moved(img, deg=0.0, dx=0.0, dy=0.0, gain=1.0, seed=1):
    """Return (the camera picture of a part that is turned and moved, its true position)."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    turn, mid = np.array([[c, -s], [s, c]]), np.array([W / 2, H / 2])
    m = np.column_stack([turn, mid + [dx, dy] - turn @ mid])
    out = cv2.warpAffine(img, m, (W, H), borderValue=(200, 200, 200)).astype(np.float32) * gain
    return np.clip(out + np.random.default_rng(seed).normal(0, 4, img.shape), 0, 255).astype(np.uint8), m


def error(found, true):
    pts = np.array([[100, 80], [860, 80], [480, 270], [100, 460], [860, 460]], float)
    return max(np.linalg.norm(found[:, :2] @ p + found[:, 2] - true[:, :2] @ p - true[:, 2]) for p in pts)


def result(part, areas=(), line_up=True):
    """Compare a camera picture with the good board like the engine does. Returns (percent, areas)."""
    ref = board()
    pos = align.Aligner(ref).find(part) if line_up else np.eye(2, 3)
    assert pos is not None
    img, valid = align.warp(part, pos), align.inside(pos, ref.shape)
    return analysis.difference(img, ref, valid=valid)[0], analysis.check_areas(img, ref, areas, valid)


# ------------------------------------------------------------ the position
@pytest.mark.parametrize("deg, dx, dy, gain", [
    (0, 0, 0, 1), (0, 25, -14, 1), (3, 0, 0, 1), (-6, 60, 35, 0.85), (12, -80, 40, 1.1)])
def test_the_position_is_found(deg, dx, dy, gain):
    img, true = moved(board(), deg, dx, dy, gain)
    found = align.Aligner(board()).find(img)
    assert found is not None and error(found, true) < 1


@pytest.mark.parametrize("size", [0.98, 1.02])
def test_a_small_difference_in_size_is_corrected(size):
    m = np.array([[size, 0, W / 2 * (1 - size) + 20], [0, size, H / 2 * (1 - size) - 10]])
    img = cv2.warpAffine(board(), m, (W, H), borderValue=(200, 200, 200))
    assert error(align.Aligner(board()).find(img), m) < 2      # without the correction: 10 pixels
    assert result(img)[0] < 0.5


def test_a_missing_part_does_not_change_the_position():
    img, true = moved(board(missing=True), 4, 30, 20)
    assert error(align.Aligner(board()).find(img), true) < 1


@pytest.mark.parametrize("img", [
    np.zeros((H, W, 3), np.uint8),                                              # black
    np.random.default_rng(0).integers(0, 255, (H, W, 3), dtype=np.uint8),       # only noise
    board()[:, ::-1].copy(),                                                    # a different part
], ids=["black", "noise", "mirrored"])
def test_a_wrong_picture_has_no_position(img):
    a = align.Aligner(board())
    assert a.find(img) is None and a.last is None


def test_a_reference_without_details_has_no_position():
    plain = np.full((H, W, 3), 120, np.uint8)
    assert align.Aligner(plain).find(plain) is None


# ------------------------------------------------------------ the alarm
NOT_IN_VIEW = analysis.AreaResult(None, False, "not in view")
AREA = [{"name": "R5", "box": [420, 240, 510, 290], "limit": 5.0}]


@pytest.mark.parametrize("deg, dx, dy", [(0, 0, 0), (0, 22, -9), (3, 10, 5), (-5, -40, 30)])
def test_a_good_part_gives_no_alarm_and_a_missing_part_does(deg, dx, dy):
    pct, [(area, alarm, *_)] = result(moved(board(), deg, dx, dy)[0], AREA)
    assert pct < 0.5 and area < 5 and alarm is False
    pct, [(area, alarm, *_)] = result(moved(board(missing=True), deg, dx, dy)[0], AREA)
    assert pct < 2                                 # the alarm of the full picture does not find it
    assert area > 20 and alarm is True


def test_without_the_position_a_good_part_gives_a_false_alarm():
    pct, _ = result(moved(board(), 3, 22, -9)[0], line_up=False)
    assert pct > 2


def test_the_empty_edge_does_not_count():
    img, _ = moved(board(), 0, 200, 0)
    assert result(img)[0] < 0.5


def test_an_area_that_is_not_in_view_has_no_result():
    img, _ = moved(board(), 0, -200, 0)
    edge = [{"name": "Edge", "box": [0, 100, 90, 200], "limit": 5.0}]
    assert result(img, edge)[1] == [NOT_IN_VIEW]


def test_an_area_at_the_border_and_outside():
    boxes = [[900, 500, 960, 540], [2000, 2000, 2100, 2100]]
    good, outside = result(moved(board())[0], [{"box": b, "limit": 5.0} for b in boxes])[1]
    assert good.alarm is False and outside == NOT_IN_VIEW


def higher(img, dx, dy):
    """The picture of a board that is higher than its base: the middle moves more than the rest."""
    out = img.copy()
    out[150:400, 300:660] = img[150 - dy:400 - dy, 300 - dx:660 - dx]
    return out


def test_an_area_on_a_higher_board_is_followed():
    img = moved(higher(board(), 18, -7))[0]
    _, [r] = result(img, AREA)
    assert r.alarm is False and r.pct < 5
    assert np.abs(r.place[:, :2] @ [465, 265] + r.place[:, 2] - [465 + 18, 265 - 7]).max() < 2
    _, [r] = result(moved(higher(board(missing=True), 18, -7))[0], AREA)
    assert r.alarm is True and r.pct > 20


def test_hidden_surroundings_are_not_an_alarm():
    img = moved(board())[0]
    img[60:260, 80:320] = np.random.default_rng(3).integers(90, 200, (200, 240, 3), dtype=np.uint8)
    area = [{"name": "A", "box": [150, 120, 250, 190], "limit": 5.0}]        # with other parts around it
    assert result(img, area)[1] == [analysis.AreaResult(None, False, "not checked")]


def test_a_missing_part_on_a_plain_base_is_an_alarm():
    ref = np.full((H, W, 3), 120, np.uint8)
    cv2.rectangle(ref, (430, 250), (500, 280), (230, 230, 230), -1)
    [r] = analysis.check_areas(np.full((H, W, 3), 120, np.uint8), ref, AREA)
    assert r.alarm is True


# ------------------------------------------------------------ the engine
def engine(img, mode="Off", line_up=True, live=False):
    e = app.Engine(None, print)
    e.ref, e.areas, e.cmp_mode, e.line_up = board(), AREA, mode, line_up
    return e, e.check_reference(img, live)


def test_the_picture_stays_as_it_is_when_the_user_does_not_compare():
    img, true = moved(board(missing=True), 3, 20, 10)
    e, (shown, valid) = engine(img)
    assert shown is img and valid is None
    assert e.match is True and e.found[0][1].alarm is True
    assert error(e.place, true) < 1                # so the box of the area is drawn on the part


def test_the_picture_fits_the_reference_while_the_user_compares():
    e, (shown, valid) = engine(moved(board(), 3, 20, 10)[0], "Difference")
    out = app.compare(shown, e.ref, "Difference", 0, valid)
    assert out.mean() < 6                          # only noise: also the empty edge is black
    assert np.array_equal(e.place, np.eye(2, 3))


def test_a_wrong_part_is_not_compared():
    img = board()[:, ::-1].copy()
    e, (shown, _) = engine(img, "Split")
    assert shown is img and e.match is False and e.diff is None and e.place is None
    assert e.found == [(AREA[0], analysis.AreaResult(None, False, "not checked"))]


@pytest.mark.parametrize("result, text", [
    ((None, False, "not checked"), "not checked"), ((3.04, False), "3.0 %"), ((23.8, True), "23.8 % !")])
def test_the_text_of_an_area(result, text):
    assert app.area_text(analysis.AreaResult(*result)) == text


def test_without_line_up_the_old_comparison_is_used():
    img, _ = moved(board(), 0, 30, 0)
    e, _ = engine(img, line_up=False)
    assert e.match is None and e.diff > 2


def test_the_live_picture_does_not_search_for_each_frame(monkeypatch):
    e, _ = engine(moved(board())[0], live=True)
    monkeypatch.setattr(e.aligner[1], "find", lambda img: pytest.fail("searched again"))
    e.check_t = app.time.time()
    e.check_reference(moved(board(), seed=2)[0], True)


def test_no_reference_or_another_size():
    e, _ = engine(board())
    e.check_reference(np.zeros((100, 100, 3), np.uint8), False)
    assert (e.diff, e.found, e.match, e.place) == (None, [], None, None)


# ------------------------------------------------------------ the file
def test_the_areas_are_saved_with_the_reference(tmp_path):
    p = tmp_path / "ref.png"
    app.save_image(p, board(), {"mm_per_px": 0.01, "areas": AREA})
    assert app.load_areas(p, (W, H)) == AREA
    img, meta = app.load_image(p)
    assert np.array_equal(img, board()) and meta == {"mm_per_px": 0.01}


def test_bad_areas_in_a_file_are_ignored(tmp_path):
    p = tmp_path / "ref.png"
    bad = [{"name": "a"}, 5]
    app.save_image(p, board(), {"areas": bad})
    assert app.load_areas(p, (W, H)) == []
    app.save_image(p, board(), {"areas": [{"name": "x", "limit": 5, "box": [0, 0, 5000, 10]}, *AREA]})
    assert app.load_areas(p, (W, H)) == AREA
    app.save_image(p, board(), {})
    assert app.load_areas(p, (W, H)) == []
