"""Micro View - an app to view, measure and inspect parts with a USB microscope.

The package has these modules:
    app          the main window, the camera and engine threads, and all tools
    help         tooltips with moving pictures, the guided tour and the Help menu
    project      project files: one SQLite file with the settings and all captures
    calibration  printable calibration grids, written as PDF
    themes       the colour themes
    analysis     edge snap, object count, lens correction, code reader, difference, PDF report
    align        lines up a picture with the reference picture
    stitch       live stitching: one large picture from a moving part
    controls     the controls inside the camera: exposure, gain, white balance and focus
    single       one window for each settings folder: a second start shows the open window
    paths        where the app keeps its files, and how it opens a file in another program
    update       asks GitHub for a newer version, and updates this copy of the app

Start the app with the file microview.pyw in the folder above this one, or with
"python -m microview".

Author: David Libby
"""

__version__ = "1.8.4"
__author__ = "David Libby"
