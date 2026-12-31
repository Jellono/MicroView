"""Tests for the final line-up of stitching (microview/lineup.py and Stitcher.finish).

Author: David Libby
"""
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from microview import lineup, stitch  # noqa: E402

W, H = 640, 360


@pytest.fixture(scope="module")
def big():
    """A picture with detail at many sizes, and no repeats."""
    rng = np.random.default_rng(5)
    img = np.zeros((1400, 2000, 3), np.float32)
    for size in (6, 20, 70):
        layer = rng.random((1400 // size + 2, 2000 // size + 2, 3)).astype(np.float32)
        img += cv2.resize(layer, (2000, 1400), interpolation=cv2.INTER_CUBIC)
    for _ in range(700):
        at = (int(rng.integers(0, 2000)), int(rng.integers(0, 1400)))
        cv2.circle(img, at, int(rng.integers(3, 14)), tuple(float(v) for v in rng.random(3) * 4), -1)
    return cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


def ring(big, drift):
    """Return a Stitcher with pieces around an area. Piece k is off by k * drift pixels, as errors that add up."""
    places = [(100 + 150 * i, 100) for i in range(6)] + [(850, 100 + 110 * i) for i in range(1, 6)]
    places += [(850 - 150 * i, 650) for i in range(1, 6)] + [(100, 650 - 110 * i) for i in range(1, 5)]
    st = stitch.Stitcher()
    st.add(big[100:100 + H, 100:100 + W])
    for k, (x, y) in enumerate(places[1:], 1):
        frame = big[y:y + H, x:x + W].copy()
        found, s = st.details(frame)
        at = x - 100 + k * drift[0], y - 100 + k * drift[1]
        st.remember(frame, found, np.float32([[1, 0, at[0] * s], [0, 1, at[1] * s]]), s)
        assert st.room(round(at[0]), round(at[1]))
        st.paste(frame, round(at[0]), round(at[1]))
        st.box = (0, 0, max(st.box[2], round(at[0]) + W), max(st.box[3], round(at[1]) + H))
    st.pieces = len(places)
    return st, [(x - 100, y - 100) for x, y in places]


def test_a_move_survives_the_change_of_units():
    move = np.array([[0.98, -0.1, 300.0], [0.11, 1.01, -40.0], [2e-5, -1e-5, 1.0]])
    assert np.allclose(lineup.to_move(lineup.from_move(move, W, H), W, H), move)


def test_the_line_up_closes_a_ring(big):
    st, true = ring(big, (1.5, 1.0))
    seen = []
    out = st.finish(seen.append)
    before, after = st.off
    assert before > 15 and after < 1
    for piece, (x, y) in zip(st.placed, true):
        middle = piece.move @ (W / 2, H / 2, 1)
        assert np.hypot(middle[0] / middle[2] - W / 2 - x, middle[1] / middle[2] - H / 2 - y) < 3
    assert seen == sorted(seen) and 0 <= seen[0] and seen[-1] == 1.0
    # The final picture is the object again.
    part = big[100:100 + H, 100:100 + W].astype(int)
    assert np.abs(out[:H, :W].astype(int) - part).mean() < 6


def test_pieces_that_fit_are_not_drawn_again(big):
    st, _ = ring(big, (0.0, 0.0))
    live = st.result()
    assert np.array_equal(st.finish(), live)


def test_a_piece_without_a_link_moves_with_the_piece_before_it(big):
    st, _ = ring(big, (1.5, 1.0))
    # A flat piece next to the last one: it has no detail, so nothing can link it.
    last = st.placed[-1]
    move = last.move.copy()
    move[0, 2] -= 200
    st.placed.append(lineup.Piece(cv2.imencode(".jpg", np.full((H, W, 3), 90, np.uint8))[1],
                                  np.zeros((0, 2)), None, move))
    moves, before, after = lineup.line_up(st.placed, st.size, stitch._Bytes(st.pairs, hasattr(cv2, "SIFT_create")))
    assert after < before
    assert abs(moves[-1][0, 2] - moves[-2][0, 2] + 200) < 4 and abs(moves[-1][1, 2] - moves[-2][1, 2]) < 4


def test_a_wrong_link_does_not_pull_the_pieces():
    rng = np.random.default_rng(1)
    xs = np.array([[1, 0, 0.3 * k, 0, 1, 0, 0, 0] for k in range(4)], float)
    links = {}
    for i in range(4):
        for j in range(i):
            a = rng.random((30, 2)) - 0.5
            links[i, j] = a, a + (0.3 * (i - j), 0)
    a, b = links[3, 0]
    links[3, 0] = a, b + 0.2                      # this link is 20 % of the frame off
    out = lineup.solve(xs, links, lineup.TURN_ONLY, 8, 0.01)
    assert np.abs(out[:, [2, 5]] - xs[:, [2, 5]]).max() < 0.002


def test_without_pieces_finish_gives_the_live_picture(big, monkeypatch):
    assert stitch.Stitcher().finish() is None
    monkeypatch.setattr(stitch, "PIECE_BYTES", 1000)
    st = stitch.Stitcher()
    st.add(big[:H, :W])
    assert st.placed is None                      # too much memory: the pieces are dropped
    st.add(big[:H, 5:5 + W])
    assert np.array_equal(st.finish(), st.result())


@pytest.mark.parametrize("fails", [False, True])
def test_the_button_is_locked_while_the_app_joins_the_pieces(fails):
    # A second click during the joining would start a new run, and the finished picture would cancel it.
    app = pytest.importorskip("microview.app")

    class Button:
        text, locked = "", False

        def config(self, text, style=None):
            self.text = text

        def state(self, spec):
            self.locked = spec == ["disabled"]

    class Joined:
        pieces = 5

        def finish(self, progress):
            progress(0.5)
            if fails:
                raise RuntimeError("test")
            return np.zeros((4, 4, 3), np.uint8)

    jobs, shown = [], []

    class Window:
        toggle_stitch, show_joining = app.App.toggle_stitch, app.App.show_joining
        stitch, joining, stitch_btn = {"st": Joined()}, None, Button()
        eng = type("Eng", (), {"adj": dict(app.DEFAULT_ADJ), "still": None})()
        uiq = type("Queue", (), {"put": staticmethod(lambda f: jobs.append(f))})()
        mark_dirty = say = mmpp = record = lambda self, *a, **k: None

        def show_still(self, img, mmpp, name):
            shown.append(img)

        def background(self, work, done):
            self.work, self.done = work, done

    window = Window()
    window.toggle_stitch()
    assert window.stitch_btn.locked and "0 %" in window.stitch_btn.text
    window.toggle_stitch()                        # the second click does nothing
    assert window.stitch is None and window.joining
    if fails:
        with pytest.raises(RuntimeError):
            window.work()
    else:
        window.done(window.work())
    jobs.pop(0)()
    assert "50 %" in window.joining
    jobs.pop(0)()
    assert window.joining is None and not window.stitch_btn.locked and window.stitch_btn.text == "Start stitching"
    assert len(shown) == (0 if fails else 1)
