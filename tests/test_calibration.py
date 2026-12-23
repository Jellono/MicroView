"""Tests for the printable calibration grids (microview/calibration.py).

Author: David Libby
"""
import re
import zlib

import pytest

from microview import calibration


@pytest.mark.parametrize("kind", list(calibration.GRIDS))
def test_pdf_is_well_formed(kind):
    pdf = calibration.grid_pdf(kind)
    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.rstrip().endswith(b"%%EOF")
    # The number after "startxref" must be the byte position of the cross-reference table.
    xref = int(re.search(rb"startxref\n(\d+)", pdf).group(1))
    assert pdf[xref:xref + 4] == b"xref"
    # Every position in that table must point at the start of its object.
    offsets = [int(m) for m in re.findall(rb"(\d{10}) 00000 n", pdf)]
    assert len(offsets) == 6
    for number, offset in enumerate(offsets, 1):
        assert pdf[offset:].startswith(b"%d 0 obj" % number)
    assert b"/PrintScaling /None" in pdf                   # a viewer must not scale the page


def page_content(kind):
    pdf = calibration.grid_pdf(kind)
    start = pdf.index(b"stream\n") + 7
    return zlib.decompress(pdf[start:pdf.index(b"\nendstream")]).decode("ascii")


@pytest.mark.parametrize("kind, squares_wide, square_points", [("Metric", 18, 72 / 2.54), ("Imperial", 7, 72.0)])
def test_grid_is_at_exact_scale(kind, squares_wide, square_points):
    """The outer lines of the grid must be the right distance apart, in PDF points (1/72 inch)."""
    xs = sorted({float(m) for m in re.findall(r"^(\d+\.\d+) \d+\.\d+ m ", page_content(kind), re.M)})
    grid = calibration.GRIDS[kind]
    width = squares_wide * square_points
    left = (calibration.PAGE_W - width) / 2
    assert grid["cols"] == squares_wide
    assert xs[0] == pytest.approx(left, abs=0.01)
    assert any(x == pytest.approx(left + width, abs=0.01) for x in xs)


def test_page_carries_the_app_name():
    assert "(Micro View)" in page_content("Metric")


def test_grid_file_writes_a_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(calibration, "FOLDER", tmp_path / "calibration")
    path = calibration.grid_file("Metric")
    assert path.read_bytes() == calibration.grid_pdf("Metric")
    path.write_bytes(b"kept")
    assert calibration.grid_file("Metric").read_bytes() == b"kept"         # an existing file is left alone
    assert calibration.grid_file("Metric", fresh=True).read_bytes() != b"kept"
