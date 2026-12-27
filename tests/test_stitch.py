"""Tests for live stitching (microview/stitch.py).

Each test moves a window over one large test picture, as the microscope moves over a
part, and gives the frames to a Stitcher. The result must be that large picture again.

Author: David Libby
"""
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from microview import stitch  # noqa: E402

W, H = 320, 240               # the size of a frame in these tests


def scene(width=1400, height=1000, seed=3):
    """Return a picture with detail at many sizes and no repeats, like a real surface."""
    rng = np.random.default_rng(seed)
    img = np.zeros((height, width, 3), np.float32)
    for size in (8, 24, 80):
        layer = rng.random((height // size + 2, width // size + 2, 3)).astype(np.float32)
        img += cv2.resize(layer, (width, height), interpolation=cv2.INTER_CUBIC)
    for _ in range(250):
        centre = (int(rng.integers(0, width)), int(rng.integers(0, height)))
        cv2.circle(img, centre, int(rng.integers(3, 14)), tuple(float(v) for v in rng.random(3) * 3), -1)
    return cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


def walk(points, step=9):
    """Yield the positions of a slow move through the given corner points."""
    x, y = points[0]
    yield x, y
    for tx, ty in points[1:]:
        while (x, y) != (tx, ty):
            x += max(-step, min(step, tx - x))
            y += max(-step, min(step, ty - y))
            yield x, y


def run(big, points, **kw):
    """Stitch the frames of a walk over "big". Return the Stitcher."""
    st = stitch.Stitcher(**kw)
    for x, y in walk(points):
        st.add(big[y:y + H, x:x + W])
    return st


def test_a_move_to_the_right_gives_one_wide_picture():
    big = scene()
    st = run(big, [(100, 100), (700, 100)])
    out = st.result()
    assert st.pieces > 5
    assert abs(out.shape[1] - (600 + W)) <= 60 and out.shape[0] == H
    # The first frame is the top left corner, so the result must equal that part of the scene.
    want = big[100:100 + H, 100:100 + out.shape[1]]
    assert np.abs(out.astype(int) - want).mean() < 6


def test_a_move_in_all_four_directions_keeps_each_piece_in_place():
    big = scene()
    # Right, down, left and up again: the canvas must grow on all sides, and the last
    # position must be the first one again.
    st = run(big, [(500, 400), (900, 400), (900, 700), (200, 700), (200, 150), (500, 150), (500, 400)])
    assert abs(st.pos[0]) <= 6 and abs(st.pos[1]) <= 6
    out = st.result()
    assert abs(out.shape[1] - (700 + W)) <= 60 and abs(out.shape[0] - (550 + H)) <= 60
    # Find the offset of the result in the scene from the known start, then compare all
    # pixels that the microscope saw.
    ox, oy = 500 - st.origin[0], 400 - st.origin[1]
    x, y, w, h = cv2.boundingRect(st.mask)
    seen = st.mask[y:y + h, x:x + w] > 0
    want = big[oy + y:oy + y + h, ox + x:ox + x + w]
    assert seen.mean() > 0.5
    assert np.abs(out.astype(int) - want)[seen].mean() < 8


def test_a_still_part_adds_no_pieces():
    big = scene()
    st = stitch.Stitcher()
    for _ in range(20):
        st.add(big[300:300 + H, 300:300 + W])
    assert st.pieces == 1 and st.state == stitch.OK and st.result().shape[:2] == (H, W)


def test_a_jump_to_another_place_is_reported_as_lost_and_adds_nothing():
    big = scene()
    st = run(big, [(100, 100), (300, 100)])
    pieces = st.pieces
    for _ in range(6):
        st.add(big[650:650 + H, 950:950 + W])           # a place with no overlap
    assert st.state == stitch.LOST and st.pieces == pieces
    st.add(big[100:100 + H, 300:300 + W])               # back where the position was known
    assert st.state in (stitch.OK, stitch.ADDED)


def test_a_flat_picture_without_detail_is_lost_not_guessed():
    flat = np.full((H, W, 3), 128, np.uint8)
    st = stitch.Stitcher()
    for _ in range(6):
        st.add(flat)
    assert st.pieces == 1 and st.state == stitch.LOST


def test_a_repeating_grid_does_not_send_the_position_to_a_wrong_square():
    # A grid looks the same after a shift of one square. The check of the overlap and the
    # small steps must keep the position right.
    big = np.full((900, 1400, 3), 200, np.uint8)
    big[::50, :] = 30
    big[:, ::50] = 30
    noise = np.random.default_rng(1).integers(0, 25, big.shape, dtype=np.uint8)   # paper texture
    big = cv2.subtract(big, noise)
    st = run(big, [(100, 100), (600, 100)])
    assert abs(st.pos[0] - 500) <= 8 and abs(st.pos[1]) <= 4


def test_the_mosaic_stops_at_its_size_limit():
    big = scene()
    st = run(big, [(100, 100), (900, 100)], max_pixels=W * H * 2)
    assert st.state == stitch.FULL
    w, h = st.extent()
    assert w * h <= W * H * 2


@pytest.mark.parametrize("w, h", [(320, 180), (640, 360), (1280, 720), (320, 240)])
def test_the_position_search_does_not_change_the_pictures(w, h):
    # Some builds of OpenCV write into the pictures that phaseCorrelate() gets. A changed key
    # frame makes all later positions wrong.
    big = scene(1700, 1000)
    st = stitch.Stitcher()
    st.add(big[100:100 + h, 100:100 + w])
    key, small = st.key_small, st.small(big[100:100 + h, 130:130 + w])
    before = key.copy(), small.copy(), st.window.copy()
    for _ in range(3):
        dx, dy = st.locate(small)
        assert abs(dx - 30) <= w / 160 and abs(dy) <= w / 160        # half a pixel of the small copy
    assert all(np.array_equal(a, b) for a, b in zip(before, (key, small, st.window), strict=True))


def test_wide_frames_keep_their_position():
    big, (w, h) = scene(1700, 1000), (640, 360)       # 16:9, as 1920x1080
    st, states = stitch.Stitcher(), []
    for x, y in walk([(100, 100), (700, 100), (700, 400)], step=15):
        states.append(st.add(big[y:y + h, x:x + w]))
        assert abs(st.pos[0] - (x - 100)) <= 6 and abs(st.pos[1] - (y - 100)) <= 6
    assert stitch.LOST not in states and st.pieces > 5


def test_a_frame_of_another_size_is_refused():
    st = stitch.Stitcher()
    st.add(np.zeros((H, W, 3), np.uint8))
    with pytest.raises(ValueError):
        st.add(np.zeros((H // 2, W, 3), np.uint8))


def test_the_preview_shows_where_the_view_is():
    big = scene()
    st = run(big, [(100, 100), (700, 100)])
    small, (x0, y0, x1, y1) = st.preview(200)
    assert max(small.shape[:2]) == 200
    assert x1 > small.shape[1] * 0.8 and x0 > small.shape[1] * 0.4       # the view is at the right end
    assert stitch.Stitcher().preview() == (None, None) and stitch.Stitcher().result() is None
