"""Tests for the simulation of a microscope in the hand (tools/stitch_sim.py).

The simulation makes the frames of a run by hand from one picture, with the true place of
each frame. These tests run short cases and set limits for the result of stitching.

Author: David Libby
"""
import sys
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import stitch_sim as sim  # noqa: E402

SHORT = [(150, 150), (900, 150), (900, 500)]          # a short path: a row and a turn down


@pytest.fixture(scope="module")
def big():
    return sim.scene()


def test_the_same_seed_gives_the_same_run():
    hand = sim.CASES["hand"][0]
    assert sim.path(SHORT, hand, seed=4) == sim.path(SHORT, hand, seed=4)
    assert sim.path(SHORT, hand, seed=4) != sim.path(SHORT, hand, seed=5)


def test_the_path_stays_inside_the_limits_of_the_hand():
    hand = sim.CASES["rough"][0]
    truth = sim.path(sim.ROWS, hand, seed=1)
    assert truth[0].turn == 0 and truth[0].zoom == 1 and truth[0].blur == 0 or hand.soft == 0
    assert max(abs(t.turn) for t in truth) <= hand.turn
    assert max(abs(t.zoom - 1) for t in truth) <= hand.zoom + 1e-9
    assert any(t.moving for t in truth) and not truth[0].moving
    # The autofocus: soft while the view moves, sharp after "settle" frames at rest.
    assert all(t.blur == hand.soft for t in truth if t.moving)
    assert min(t.blur for t in truth) == 0


def test_a_frame_shows_the_object_at_the_true_place(big):
    t = sim.Truth(300, 200, 0.0, 1.0, 0.0, 1.0, False)
    w, h = sim.SIZE
    assert np.array_equal(sim.frame(big, t), big[200:200 + h, 300:300 + w])
    turned = sim.frame(big, t._replace(turn=10.0))
    assert turned.shape == (h, w, 3) and not np.array_equal(turned, big[200:200 + h, 300:300 + w])
    # The middle of the view stays in its place when the view turns.
    assert np.abs(turned[h // 2 - 3:h // 2 + 3, w // 2 - 3:w // 2 + 3].astype(int)
                  - big[200 + h // 2 - 3:200 + h // 2 + 3, 300 + w // 2 - 3:300 + w // 2 + 3]).mean() < 12


def test_on_a_stand_the_result_is_the_object(big):
    hand = sim.CASES["stand"][0]
    report, out = sim.simulate(big, sim.path(SHORT, hand), hand)
    assert report["cover"] > 0.95 and report["pieces"] >= 8
    assert report["error_max"] <= 1.0 and report["differ"] < 1.0 and report["lost"] == 0
    assert out.shape[1] > sim.SIZE[0] * 2


@pytest.mark.parametrize("name, error, cover", [("steady", 5, 0.95), ("hand", 10, 0.93), ("focus", 6, 0.93)])
def test_stitching_follows_a_hand(big, name, error, cover):
    hand = sim.CASES[name][0]
    report, _ = sim.simulate(big, sim.path(SHORT, hand), hand)
    assert report["cover"] >= cover, report
    assert report["error_max"] <= error, report
    assert report["lost"] <= 0.05, report


def test_a_path_that_comes_back_to_its_start_closes(big):
    # The errors of the pieces add up on the way around. The line-up at the end takes them away.
    hand = sim.CASES["loop"][0]
    loop = [(150, 150), (1050, 150), (1050, 750), (150, 750), (150, 250)]
    report, _ = sim.simulate(big, sim.path(loop, hand, seed=1), hand, seed=1)
    assert report["fit"][0] > 8, report
    assert report["fit"][1] < 6 and report["fit"][1] < report["fit"][0] * 0.6, report
    # The line-up must not bend the picture: a measurement over a long distance stays valid.
    assert report["place"][1] < report["place"][0] * 1.3, report


def test_the_report_is_one_line(big, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(sim, "ROWS", SHORT)
    assert sim.main(["stand", "--out", str(tmp_path)]) == 0
    text = capsys.readouterr().out.strip().splitlines()
    assert len(text) == 1 and text[0].startswith("stand") and "cover" in text[0]
    assert (tmp_path / "stand.png").is_file()
    with pytest.raises(SystemExit):
        sim.main(["no_such_case"])
