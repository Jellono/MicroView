"""Printable calibration grids for Micro View.

Each grid is a one-page vector PDF at exact scale (US Letter), written without
any extra package. The files live in the "calibration" folder next to the app.
Run this file to write them again:  python -m microview.calibration

How this file fits with the other files
    microview/app.py  is the app. Its "Print calibration grid" button reads GRIDS
                    for the list of grids and calls grid_file() for the PDF to
                    print or open.
    This file       has no user interface and needs only the standard library.

Why the PDF is written by hand
    The grid must print at exact size. A vector PDF gives exact line positions,
    and the page asks the printer dialog not to scale it. Writing the few PDF
    objects directly keeps the app free of a PDF package.

Main parts, in order
    1. Constants    the folder, the page size, the colours and the grids (GRIDS).
    2. _circle      the path of a circle, for the logo.
    3. grid_pdf     draws one grid and builds the PDF bytes.
    4. grid_file    returns the path of a grid file, and writes it when needed.

All lengths in a PDF are in points. One point is 1/72 inch. The origin of the
page is its bottom left corner, and y grows upward.

Author: David Libby
"""
import zlib
from pathlib import Path

from . import paths

FOLDER = Path(__file__).resolve().parent.parent / "calibration"
MM = 72 / 25.4                            # PDF points per millimetre
PAGE_W, PAGE_H = 612, 792                 # US Letter, in points
DARK, TEAL, LIGHT = "0.071 0.090 0.106", "0.208 0.761 0.631", "0.875 0.906 0.925"   # the app's colours

# The grids the app offers. The key is the name the app uses. Each grid has these values:
#   file   the name of the PDF in FOLDER.
#   label  the text of the choice in the app.
#   unit: points per tick.  per: ticks per square.  ticks: (every n ticks, half length in ticks), longest first.
#   cols, rows  the number of squares across and down. The whole grid must fit on the page.
#   sub    the line under the title in the page header.
#   check  the full size of the grid, so the user can check the print with a ruler.
# A tick is the smallest step of the grid: 1 mm, or 1/16 inch. All drawing below counts in ticks.
# In "ticks", the first entry that divides the tick number gives the length. So a tick at 5 mm is
# longer than its neighbours, and the inch grid looks like a ruler (1/2, 1/4, 1/8, 1/16).
GRIDS = {
    "Metric": dict(file="MicroView-calibration-grid-metric.pdf", label="Metric: 1 cm squares, 1 mm ticks",
                   unit=MM, per=10, cols=18, rows=24, ticks=((5, 1.0), (1, 0.5)),
                   sub="Calibration grid: 1 cm squares, ticks every 1 mm (longer at 5 mm)",
                   check="180 mm wide and 240 mm high"),
    "Imperial": dict(file="MicroView-calibration-grid-inch.pdf", label="Imperial: 1 in squares, 1/16 in ticks",
                     unit=72 / 16, per=16, cols=7, rows=9, ticks=((8, 1.4), (4, 1.0), (2, 0.65), (1, 0.4)),
                     sub="Calibration grid: 1 in squares, ticks every 1/16 in (longer at 1/8, 1/4 and 1/2 in)",
                     check="7 in wide and 9 in high"),
}


def _circle(x, y, r):
    """Return the PDF path of a circle with centre (x, y) and radius r, in points.

    PDF has no circle operator. Four Bezier curves, one per quarter, draw the circle.
    With the control points at 0.5523 times the radius, the curve is very close to a true circle.
    The caller adds the operator that strokes or fills the path.
    """
    k = r * 0.5523
    return (f"{x + r:.2f} {y:.2f} m {x + r:.2f} {y + k:.2f} {x + k:.2f} {y + r:.2f} {x:.2f} {y + r:.2f} c "
            f"{x - k:.2f} {y + r:.2f} {x - r:.2f} {y + k:.2f} {x - r:.2f} {y:.2f} c "
            f"{x - r:.2f} {y - k:.2f} {x - k:.2f} {y - r:.2f} {x:.2f} {y - r:.2f} c "
            f"{x + k:.2f} {y - r:.2f} {x + r:.2f} {y - k:.2f} {x + r:.2f} {y:.2f} c")


def grid_pdf(kind):
    """Return the PDF for one grid, as bytes.

    kind  a key of GRIDS: "Metric" or "Imperial".

    The function has two stages. First it collects the drawing commands of the page in the
    list c. Then it packs them, with the page and font objects, into a PDF file.
    The function writes no file. grid_file() does that.
    """
    g = GRIDS[kind]
    # nx, ny: size of the grid in ticks.  w, h: the same in points.
    # x0, y0: bottom left corner of the grid, placed so the grid is in the centre of the page.
    u, per = g["unit"], g["per"]
    nx, ny = g["cols"] * per, g["rows"] * per
    w, h = nx * u, ny * u
    x0, y0 = (PAGE_W - w) / 2, (PAGE_H - h) / 2
    c = []

    def line(xa, ya, xb, yb):
        """Add a line from (xa, ya) to (xb, yb), given in ticks from the grid corner."""
        c.append(f"{x0 + xa * u:.3f} {y0 + ya * u:.3f} m {x0 + xb * u:.3f} {y0 + yb * u:.3f} l")

    def half(i):
        """Return half the length of tick number i, in ticks. See "ticks" in GRIDS."""
        return next(length for every, length in g["ticks"] if i % every == 0)

    def text(x, y, font, size, s, colour="0 0 0"):
        """Add one line of text with its left end on the baseline at (x, y), in points.

        font is "F1" (Helvetica) or "F2" (Helvetica-Bold). colour is three numbers from 0 to 1.
        A PDF string stands between brackets, so brackets and backslashes in s get a backslash.
        """
        s = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        c.append(f"{colour} rg BT /{font} {size} Tf {x:.2f} {y:.2f} Td ({s}) Tj ET")

    # ---- Stage 1a: the ticks.
    # Every edge of every square carries ticks, so a user can measure anywhere on the page.
    # A tick crosses its edge: it runs half(x) to each side. On the outer edges of the grid the
    # outward half is left out, so nothing sticks out of the grid. Positions on a square corner
    # (x % per == 0) get no tick, because the crossing edge is already there.
    # PDF operators used here: RG sets the line colour, w the line width, m and l make a line,
    # and S strokes all lines collected so far.
    c.append(f"0 0 0 RG {0.08 * MM:.3f} w")                 # ticks: 0.08 mm wide
    for r in range(g["rows"] + 1):
        for x in range(1, nx):
            if x % per:
                line(x, r * per - (half(x) if r else 0), x, r * per + (half(x) if r < g["rows"] else 0))
    for col in range(g["cols"] + 1):
        for y in range(1, ny):
            if y % per:
                line(col * per - (half(y) if col else 0), y, col * per + (half(y) if col < g["cols"] else 0), y)
    # ---- Stage 1b: the edges of the squares. "S" first strokes the ticks at their own width.
    c.append(f"S {0.12 * MM:.3f} w")                        # square edges: 0.12 mm wide
    for r in range(g["rows"] + 1):
        line(0, r * per, nx, r * per)
    for col in range(g["cols"] + 1):
        line(col * per, 0, col * per, ny)
    c.append("S")

    # ---- Stage 1c: the header above the grid: a dark band with the logo (a circle with a
    # cross through it), the app name and the description of the grid.
    # "rg" sets the fill colour, "re" makes a rectangle and "f" fills it.
    top = y0 + h + 3 * MM                                   # header band in the app's colours
    band = 10 * MM
    cx, cy, rad = x0 + band / 2, top + band / 2, band * 0.3
    c.append(f"{DARK} rg {x0:.2f} {top:.2f} {w:.2f} {band:.2f} re f")
    c.append(f"{TEAL} RG 1.4 w {_circle(cx, cy, rad)} S 0.7 w "
             f"{cx - rad * 1.45:.2f} {cy:.2f} m {cx + rad * 1.45:.2f} {cy:.2f} l "
             f"{cx:.2f} {cy - rad * 1.45:.2f} m {cx:.2f} {cy + rad * 1.45:.2f} l S")
    text(x0 + band + 2, top + band - 13.5, "F2", 13, "Micro View", TEAL)
    text(x0 + band + 2, top + 5.5, "F1", 8, g["sub"], LIGHT)

    # ---- Stage 1d: the instructions under the grid.
    text(x0, y0 - 11, "F1", 8, "Print at 100% (Actual size), not Fit to page. Check the print with a ruler: "
         f"the grid must measure {g['check']}.")
    text(x0, y0 - 21, "F1", 8, "In Micro View: focus on the grid, press Space, click Measure > Calibrate..., "
         "drag across a known number of ticks and type the length.")
    text(x0, y0 - 31, "F1", 7, "github.com/Jellono/MicroView", "0.45 0.45 0.45")

    # ---- Stage 2: build the PDF file.
    # A PDF is a list of numbered objects. This file has six, and they refer to each other by
    # number ("2 0 R" means object 2):
    #   1  the catalog, the start of the document. /PrintScaling /None asks the print dialog
    #      to print at 100%, which a calibration grid needs.
    #   2  the list of pages (one page).
    #   3  the page: its size, its drawing commands (object 4) and its fonts (objects 5 and 6).
    #   4  the drawing commands from stage 1, compressed with zlib (/FlateDecode).
    #   5, 6  the two fonts. Helvetica is built into every PDF reader, so no font file is needed.
    stream = zlib.compress("\n".join(c).encode("ascii"), 9)
    objs = [b"<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>" % (PAGE_W, PAGE_H),
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n%b\nendstream" % (len(stream), stream),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    # The file starts with the version line. The second line is a comment with four bytes
    # above 127. It tells programs that move the file that the content is binary, not text.
    # Then the objects follow. The byte position of each object is noted in "offsets".
    # After the objects comes the cross-reference table ("xref"): one line of exactly 20 bytes
    # per object with its position as 10 digits. Entry 0 is always the fixed "free" entry.
    # A reader starts at the end of the file: "startxref" gives the position of the table, and
    # the trailer gives the number of entries (/Size) and the catalog (/Root).
    pdf, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%b\nendobj\n" % (i, o)
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R /Info << /Title (Micro View calibration grid) >> >>\n" \
           b"startxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(pdf)


def grid_file(kind, fresh=False):
    """Return the path of one grid's PDF. Writes the file when it is missing.

    kind   a key of GRIDS: "Metric" or "Imperial".
    fresh  True writes the file again even when it is there.

    The file belongs in the calibration folder of the program. When that folder cannot be
    written (a program folder is often read-only), the file goes into the data folder of
    the user. Raises OSError when that fails too. The app calls this on the UI thread.
    """
    path = FOLDER / GRIDS[kind]["file"]
    if not fresh and path.exists():
        return path
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        path.write_bytes(grid_pdf(kind))
    except OSError:
        path = paths.data_dir() / "calibration" / GRIDS[kind]["file"]
        if fresh or not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(grid_pdf(kind))
    return path


# Run as a program: write all grid files again and print their paths.
if __name__ == "__main__":
    for name in GRIDS:
        print(grid_file(name, fresh=True))
