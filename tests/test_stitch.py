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
    assert st.state == stitch.FULL and st.nearly_full()
    assert not stitch.Stitcher().nearly_full() and not run(big, [(100, 100), (200, 100)]).nearly_full()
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
        dx, dy = st.locate(key, small)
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


def test_the_map_knows_its_empty_areas():
    big = scene()
    st = run(big, [(100, 100), (700, 100)])                 # a row: the full map has content
    assert stitch.Stitcher().empty() is None
    assert not st.empty(200).any()
    st = run(big, [(100, 100), (700, 100), (700, 600)])     # a corner: the area below the row is empty
    small, _ = st.preview(200)
    empty = st.empty(200)
    assert empty.shape == small.shape[:2]
    h, w = empty.shape
    assert empty[h - 5, 5] and not empty[5, 5] and not empty[h - 5, w - 5]


def test_a_small_hole_stays_on_the_map():
    st = run(scene(), [(100, 100), (700, 100)])
    x, y, w, h = st.bounds
    st.mask[y + 200:y + 215, x + 400:x + 415] = 0           # 15 pixels wide: less than 3 pixels of the map
    assert st.empty(200).any()


def test_empty_areas_get_stripes_and_a_line_that_moves():
    back, stripe, light, dark = (10, 20, 30), (40, 50, 60), (250, 250, 250), (0, 0, 0)
    small = np.full((60, 80, 3), 128, np.uint8)
    empty = np.zeros((60, 80), bool)
    assert stitch.show_empty(small, empty, 0, back, stripe, light, dark) is small
    empty[20:40, 30:60] = True                               # a hole
    out = stitch.show_empty(small, empty, 0, back, stripe, light, dark)
    assert (out[~empty] == 128).all() and (small == 128).all()          # content and the input are not changed
    inner = {tuple(c) for c in out[24:36, 34:56].reshape(-1, 3)}
    assert inner == {back, stripe}
    edge = {tuple(c) for c in out[20, 30:60]}
    assert edge == {light, dark}
    later = stitch.show_empty(small, empty, 1, back, stripe, light, dark)
    assert (later[20, 30:60] != out[20, 30:60]).any()                   # the line moved
    assert (later[24:36, 34:56] == out[24:36, 34:56]).all()             # the stripes did not
    # An empty area at the border of the picture has a line only where it touches content.
    empty = np.zeros((60, 80), bool)
    empty[:, 50:] = True
    out = stitch.show_empty(small, empty, 0, back, stripe, light, dark)
    assert {tuple(c) for c in out[:, 50]} == {light, dark}
    assert {tuple(c) for c in out[:, 79]} == {back, stripe}


# ------------------------------------------------------------ a hand that does not move evenly
def sharp(img):
    """Return the mean strength of the fine detail of a picture."""
    return float(np.abs(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_32F)).mean())


def seen_part(st, big, start):
    """Return (result, the same area of the scene) for a Stitcher whose first frame was at "start" on "big"."""
    out = st.result()
    x, y = st.bounds[:2]
    ox, oy = start[0] - st.origin[0] + x, start[1] - st.origin[1] + y
    return out, big[oy:oy + out.shape[0], ox:ox + out.shape[1]]


def test_the_position_is_found_again_on_any_stitched_area():
    big = scene()
    st = run(big, [(100, 100), (900, 100), (900, 500)])
    pieces = st.pieces
    for _ in range(8):                               # the hand slips to a place that is not stitched
        st.add(big[700:700 + H, 150:150 + W])
    assert st.state == stitch.LOST and st.pieces == pieces
    # Back on the first part of the walk. That is far from the last piece.
    states = [st.add(big[104:104 + H, 260:260 + W]) for _ in range(3)]
    assert states[-1] != stitch.LOST
    assert abs(st.pos[0] - 160) <= 4 and abs(st.pos[1] - 4) <= 4
    # Stitching continues from there.
    for x, y in walk([(260, 104), (260, 400)]):
        st.add(big[y:y + H, x:x + W])
    assert st.pieces > pieces and abs(st.pos[1] - 300) <= 6


def test_a_fast_move_keeps_the_position():
    # 70 pixels for each frame: the key frame is soon too far away, and the frame before helps.
    big = scene()
    st, states = stitch.Stitcher(), []
    for x, y in walk([(100, 100), (940, 100)], step=70):
        states.append(st.add(big[y:y + H, x:x + W]))
    assert stitch.LOST not in states
    assert abs(st.pos[0] - 840) <= 8 and abs(st.pos[1]) <= 4


def test_a_blurred_frame_does_not_damage_sharp_content():
    big = scene()
    st = run(big, [(100, 100), (700, 100)])
    before = st.result()
    # The same way back, with a picture that is out of focus.
    soft = cv2.GaussianBlur(big, (0, 0), 3)
    states = [st.add(soft[y:y + H, x:x + W]) for x, y in walk([(700, 100), (100, 100)])]
    assert stitch.LOST not in states
    after = st.result()
    assert after.shape == before.shape
    assert sharp(after) > sharp(before) * 0.95
    assert np.abs(after.astype(int) - before).mean() < 2


def test_a_sharp_second_pass_repairs_a_blurred_area():
    big = scene()
    soft = cv2.GaussianBlur(big, (0, 0), 3)
    st = run(soft, [(100, 100), (700, 100)])
    blurred = sharp(st.result())
    for x, y in walk([(700, 100), (100, 100)]):
        st.add(big[y:y + H, x:x + W])
    out, want = seen_part(st, big, (100, 100))
    assert sharp(out) > blurred * 1.5
    assert np.abs(out.astype(int) - want).mean() < 8


def test_a_view_at_rest_that_is_a_little_sharper_replaces_the_content():
    # The first pass was a little soft. The view then rests on one place, now in focus.
    big = scene()
    soft = cv2.GaussianBlur(big, (0, 0), 0.8)
    st = run(soft, [(100, 100), (700, 100)])
    pieces = st.pieces
    x0, y0, _, _ = st.bounds
    place = slice(y0, y0 + H), slice(x0 + 300, x0 + 300 + W)
    before = sharp(st.canvas[place])
    states = [st.add(big[100:100 + H, 400:400 + W]) for _ in range(40)]
    assert stitch.ADDED in states and st.pieces == pieces          # content replaced, and no new piece
    assert sharp(st.canvas[place]) > before * 1.1
    assert np.abs(st.canvas[place].astype(int) - big[100:100 + H, 400:400 + W]).mean() < 6


def test_a_view_at_rest_that_is_sharper_in_one_part_replaces_that_part():
    # Only the left half of the stitched area is soft. The whole view is not much sharper,
    # but its left half is.
    big = scene()
    mixed = big.copy()
    mixed[:, :400 + W // 2] = cv2.GaussianBlur(big, (0, 0), 3)[:, :400 + W // 2]
    st = run(mixed, [(100, 100), (700, 100)])
    x0, y0, _, _ = st.bounds
    left = slice(y0 + 20, y0 + H - 20), slice(x0 + 320, x0 + 300 + W // 2 - 40)
    right = slice(y0 + 20, y0 + H - 20), slice(x0 + 300 + W // 2 + 40, x0 + 280 + W)
    soft_left, sharp_right = sharp(st.canvas[left]), st.canvas[right].copy()
    for _ in range(40):
        st.add(big[100:100 + H, 400:400 + W])
    assert sharp(st.canvas[left]) > soft_left * 1.5
    assert np.abs(st.canvas[right].astype(int) - sharp_right).mean() < 2     # the sharp half stays


def test_a_view_at_rest_that_is_softer_changes_nothing():
    big = scene()
    st = run(big, [(100, 100), (700, 100)])
    before = st.result()
    soft = cv2.GaussianBlur(big, (0, 0), 1.5)
    states = [st.add(soft[100:100 + H, 400:400 + W]) for _ in range(40)]
    assert stitch.ADDED not in states[1:]
    assert np.array_equal(st.result(), before)


def test_a_check_at_rest_corrects_the_tracked_position():
    big = scene()
    soft = cv2.GaussianBlur(big, (0, 0), 0.8)
    st = run(soft, [(100, 100), (700, 100)])
    for _ in range(3):
        st.add(soft[100:100 + H, 400:400 + W])
    st.pos = st.prev_pos = (st.pos[0] + 7, st.pos[1] - 5)           # the drift of the estimate
    for _ in range(20):
        st.add(big[100:100 + H, 400:400 + W])
    assert abs(st.pos[0] - 300) <= 2 and abs(st.pos[1]) <= 2


def test_a_soft_frame_is_not_pasted_and_the_state_says_focus():
    big = scene()
    soft = cv2.GaussianBlur(big, (0, 0), 4)
    st, states, pieces = stitch.Stitcher(), [], 0
    for i, (x, y) in enumerate(walk([(100, 100), (700, 100)])):
        states.append(st.add((soft if i > 25 else big)[y:y + H, x:x + W]))
        if i == 25:
            pieces = st.pieces
    assert stitch.FOCUS in states[26:] and stitch.FOCUS not in states[:25]
    assert st.pieces == pieces and stitch.ADDED not in states[27:]
    # The position is still known, so the user sees where the view is.
    assert stitch.LOST not in states and abs(st.pos[0] - 600) <= 12


def test_a_focus_that_moves_in_and_out_adds_nothing():
    # An autofocus that searches: each frame has another sharpness.
    big = scene()
    levels = [big] + [cv2.GaussianBlur(big, (0, 0), s) for s in (1.5, 3.0)]
    st = run(big, [(100, 100), (300, 100)])
    pieces, states = st.pieces, []
    for i, (x, y) in enumerate(walk([(300, 100), (600, 100)])):
        states.append(st.add(levels[i % 3][y:y + H, x:x + W]))
    assert st.pieces == pieces and stitch.ADDED not in states
    assert stitch.FOCUS in states
    # The focus settles. The view is now past the edge of the mosaic, so there is a hole
    # between them: the frame cannot be confirmed, and nothing is pasted.
    states = [st.add(big[100:100 + H, 600:600 + W]) for _ in range(6)]
    assert st.pieces == pieces and states[-1] in (stitch.UNSURE, stitch.LOST)
    # The user moves back to the mosaic, and stitching continues from there.
    for x, y in walk([(600, 100), (350, 100), (350, 300)]):
        st.add(big[y:y + H, x:x + W])
    assert st.pieces > pieces


def test_a_move_that_is_too_fast_adds_nothing():
    big = scene()
    st, states = stitch.Stitcher(), []
    for x, y in walk([(100, 100), (940, 100)], step=70):
        states.append(st.add(big[y:y + H, x:x + W]))
    assert st.pieces == 1 and stitch.TOO_FAST in states and stitch.ADDED not in states[1:]


def view(big, x, y, turn=0.0, zoom=1.0):
    """Return the frame at (x, y) on "big" when the part is turned by "turn" degrees or seen at another size."""
    centre = (x + W / 2, y + H / 2)
    m = cv2.getRotationMatrix2D(centre, turn, zoom)
    m[:, 2] -= (x, y)
    return cv2.warpAffine(big, m, (W, H), flags=cv2.INTER_LINEAR)


@pytest.mark.parametrize("turn, zoom", [(1.5, 1.0), (-2.0, 1.0), (0.0, 1.02), (1.0, 0.985), (8.0, 1.0), (-12.0, 1.03),
                                        (3.0, 1.09), (-4.0, 0.92), (0.0, 0.85)])
def test_a_turn_or_size_change_is_corrected(turn, zoom):
    # A microscope in the hand turns, and its height changes. Real runs had turns of 8 degrees.
    big = scene()
    st = run(big, [(300, 300), (500, 300)])
    pieces = st.pieces
    for x, y in walk([(500, 300), (800, 300)]):
        st.add(view(big, x, y, turn, zoom))
    assert st.pieces > pieces
    out, want = seen_part(st, big, (300, 300))
    # The new part must lie where it is in the scene. Compare the middle rows, away from the turned edges.
    rows = slice(H // 4, 3 * H // 4)
    assert np.abs(out[rows].astype(int) - want[rows]).mean() < 9


def test_a_large_turn_is_refused():
    big = scene()
    st = run(big, [(300, 300), (500, 300)])
    pieces, before, states = st.pieces, st.result(), []
    for x, y in walk([(500, 300), (700, 300)]):
        states.append(st.add(view(big, x, y, turn=40.0)))
    assert st.pieces == pieces and stitch.ADDED not in states and stitch.TURNED in states
    assert np.array_equal(st.result(), before)


def test_a_large_change_of_height_is_refused_and_named():
    big = scene()
    st = run(big, [(300, 300), (500, 300)])
    pieces, states = st.pieces, []
    for x, y in walk([(500, 300), (700, 300)]):
        states.append(st.add(view(big, x, y, zoom=1.5)))
    assert st.pieces == pieces and stitch.HEIGHT in states and stitch.TURNED not in states


def test_many_matches_with_one_point_are_no_position():
    # When the view is off the map, many details can have one single point as their best
    # partner. That is no sign of a change of height or of a turn: the user must move back.
    st = stitch.Stitcher()
    rng = np.random.default_rng(1)
    spot = rng.integers(0, 120, (1, 128)).astype(np.float32)
    other = np.full((20, 128), 250, np.float32) - rng.integers(0, 9, (20, 128))
    frame = (rng.random((40, 2)) * 300).astype(np.float32), spot + rng.integers(0, 3, (40, 128)).astype(np.float32)
    places = (rng.random((21, 2)) * 300).astype(np.float32), np.vstack([spot, other]).astype(np.float32)
    if not hasattr(cv2, "SIFT_create"):
        pytest.skip("the descriptions of this test are those of SIFT")
    assert st.pose(frame, places) is None and st.turned is None


def test_fix_confirms_a_position_and_refuses_a_wrong_one():
    big = scene()
    st = run(big, [(100, 100), (700, 100)])
    frame = big[100:100 + H, 400:400 + W]                  # truly at mosaic position (300, 0)
    x, y, same, valid = st.fix(frame, 300 + 60, 0 - 40)    # an estimate that is some way off
    assert abs(x - 300) <= 2 and abs(y) <= 2 and same.shape == frame.shape and valid is None
    # A frame from a part of the scene that is not in the mosaic has no position.
    assert st.fix(big[700:700 + H, 900:900 + W], 300, 0) is None
    # A flat frame has no details.
    assert st.fix(np.full((H, W, 3), 128, np.uint8), 300, 0) is None

def test_a_turned_frame_leaves_its_empty_corners_out():
    big = scene()
    st = run(big, [(300, 300), (500, 300)])
    x, y, straight, valid = st.fix(view(big, 560, 300, turn=10.0), 260, 0)
    assert abs(x - 260) <= 3 and abs(y) <= 3
    # The corners of the turned frame have no content, and the middle has.
    assert valid[0, 0] == 0 and valid[-1, -1] == 0 and valid[H // 2, W // 2] == 255
    before = st.mask.copy()
    st.room(x, y)
    st.paste(straight, x, y, valid=valid)
    cx, cy = x + st.origin[0], y + st.origin[1]
    # The top right corner of the frame is outside the old mosaic. It must stay empty.
    assert st.mask[cy, cx + W - 1] == 0 and st.mask[cy + H // 2, cx + W - 20] == 255
    assert (st.mask > 0).sum() > (before > 0).sum()


def test_the_position_is_found_again_after_a_long_time_lost():
    # A real run: the view left the mosaic after the first piece, and the old code stayed lost.
    big = scene()
    st = stitch.Stitcher()
    st.add(big[300:300 + H, 300:300 + W])
    for _ in range(30):
        st.add(big[700:700 + H, 950:950 + W])           # no overlap
    assert st.state == stitch.LOST
    states = [st.add(view(big, 380, 340, turn=4.0)) for _ in range(8)]      # back, turned, half on the piece
    assert states[-1] != stitch.LOST and abs(st.pos[0] - 80) <= 4 and abs(st.pos[1] - 40) <= 4


def test_the_brightness_of_each_piece_fits_the_mosaic():
    # The camera changes its exposure during the move: up to 20 % brighter and darker.
    big = scene()
    st = stitch.Stitcher()
    for i, (x, y) in enumerate(walk([(100, 100), (900, 100)])):
        f = big[y:y + H, x:x + W].astype(np.float32) * (1 + 0.2 * np.sin(i / 6))
        st.add(np.clip(f, 0, 255).astype(np.uint8))
    out, want = seen_part(st, big, (100, 100))
    assert np.abs(out.astype(int) - want).mean() < 7


def test_the_sharpness_map_follows_the_canvas():
    big = scene()
    st = run(big, [(500, 400), (200, 400), (200, 150), (700, 150)])
    assert st.sharp.shape == st.cells(*st.canvas.shape[1::-1])
    # Each cell with content has a sharpness, and a cell far from the content has none.
    c = st.cell
    cover = cv2.resize(st.mask, st.sharp.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
    assert (st.sharp[:-1, :-1][cover[:-1, :-1]] > 0).mean() > 0.9
    assert c >= 1 and (st.sharp > 0).mean() <= (st.mask > 0).mean() + 0.1
