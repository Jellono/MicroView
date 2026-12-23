# PyInstaller build description for Micro View.
#
# Author: David Libby
#
# Build, from the top folder of the repository:
#     python -m PyInstaller packaging/microview.spec --noconfirm
# The result is the folder dist/MicroView with MicroView.exe. The installer script
# packaging/installer.iss packs that folder into one setup program.
#
# The program files of the app look for their data two folders above themselves
# (see microview/help.py and microview/calibration.py). In the packed program that
# place is the folder "_internal", so the data goes there with the same folder names.
from pathlib import Path

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / "microview.pyw")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "docs" / "guide.html"), "docs"),
        (str(ROOT / "docs" / "img"), "docs/img"),
        (str(ROOT / "calibration"), "calibration"),
        (str(ROOT / "microview" / "icon.ico"), "microview"),
        (str(ROOT / "microview" / "icon.png"), "microview"),
        (str(ROOT / "LICENSE"), "."),
    ],
    # Libraries that the app never uses. Leaving them out makes the download smaller.
    excludes=["pytest", "matplotlib", "scipy", "pandas", "IPython", "PyQt5", "PyQt6", "PySide2", "PySide6",
              "docx", "lxml", "setuptools", "pip", "wheel"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="MicroView",
    console=False,                    # a window program: no console
    icon=str(ROOT / "microview" / "icon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="MicroView")
