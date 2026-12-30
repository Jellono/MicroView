"""Search the web for the picture: copy it to the clipboard and name the page to open.

No search engine has a free, official way for a program to send a picture. So the app does not
send one. It copies the picture to the clipboard and opens the search page in the browser. The
user pastes the picture there. This also means that no picture leaves the computer before the
user pastes it.

    ENGINES     the search engines that the user can choose. The first one is the default.
    engine()    the name of a search engine that surely is in ENGINES
    small()     a copy of the picture that is not larger than the search pages need
    copy()      puts a picture on the clipboard

To add a search engine, add one line to ENGINES. Test first that its page takes a picture from
the clipboard: some pages take only a file or a link.

Author: David Libby
"""
import ctypes
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
from PIL import Image

PASTE = "Cmd+V" if sys.platform == "darwin" else "Ctrl+V"
# name -> (the address of the page, what the user does on the page).
ENGINES = {
    "Google": ("https://www.google.com/", f"Click the search box, then press {PASTE}."),
    "Bing": ("https://www.bing.com/images", "Click the camera in the search box, click the box for an image link, "
                                            f"then press {PASTE}."),
    "TinEye": ("https://tineye.com/", f"Press {PASTE}."),
}
DEFAULT = next(iter(ENGINES))
MAX_SIDE = 1600                           # pixels. The pages refuse very large files, such as a stitched picture
CF_DIB = 8                                # the Windows clipboard format for a bitmap without a file header
GMEM_MOVEABLE = 2                         # the kind of memory that the Windows clipboard asks for
TRIES = 10                                # a different program can hold the clipboard for a moment


def engine(name):
    """Return name when it is a search engine of ENGINES, else the default.

    The name comes from the settings file, which can be from another version or edited by hand.
    """
    return name if name in ENGINES else DEFAULT


def small(bgr):
    """Return the picture, made smaller when its longer side has more than MAX_SIDE pixels."""
    h, w = bgr.shape[:2]
    scale = MAX_SIDE / max(h, w)
    if scale >= 1:
        return bgr
    return cv2.resize(bgr, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)


def encode(bgr, kind):
    """Return the bytes of a BGR picture as a file of the given kind, "PNG" or "BMP"."""
    out = io.BytesIO()
    Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)).save(out, kind)
    return out.getvalue()


def copy(bgr, window=0):
    """Put a BGR picture on the clipboard. Raises OSError when that is not possible.

    window  the number of a window of the app (winfo_id()). Windows wants an owner for the
            clipboard. The other systems do not use it.
    Called on the file-work thread, because the change to a file takes time.
    """
    if os.name == "nt":
        # Two formats: browsers take the PNG, older programs take the bitmap. The bitmap is a
        # BMP file without its first 14 bytes, the file header.
        return _copy_windows({"PNG": encode(bgr, "PNG"), CF_DIB: encode(bgr, "BMP")[14:]}, window)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "picture.png"
        path.write_bytes(encode(bgr, "PNG"))
        _copy_with_program(path)


def commands(path):
    """Return the commands that can copy a PNG file on this system. The first one that works is enough."""
    if sys.platform == "darwin":
        return [["osascript", "-e", f'set the clipboard to (read (POSIX file "{path}") as «class PNGf»)']]
    # Wayland first, then X11. On a Wayland screen, xclip can seem to work and copy nothing.
    return [["wl-copy", "--type", "image/png"], ["xclip", "-selection", "clipboard", "-t", "image/png"]]


def _copy_with_program(path):
    """macOS and Linux: copy the PNG file at path with a program of the system. Raises OSError."""
    for cmd in commands(path):
        try:
            # The Linux programs read the picture from their input and stay in the background to
            # give it away. They must not keep an output of the app open, or run() waits for them.
            with open(path, "rb") as f:
                done = subprocess.run(cmd, stdin=f, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return
    need = "" if sys.platform == "darwin" else " Install wl-clipboard or xclip."
    raise OSError(f"the picture could not be copied.{need}")


def _copy_windows(formats, window):
    """Windows: put the data on the clipboard. Raises OSError.

    formats  format -> bytes. A format is a number, or a name that is registered with Windows.
    window   the owner window.

    Windows owns each memory block after SetClipboardData() has taken it. A block that it did not
    take must be freed here.
    """
    from ctypes import wintypes as w
    user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    # Without these types, ctypes cuts the 64-bit handles to 32 bits.
    user.OpenClipboard.argtypes = [w.HWND]
    user.RegisterClipboardFormatW.argtypes = [w.LPCWSTR]
    user.SetClipboardData.argtypes, user.SetClipboardData.restype = [w.UINT, w.HANDLE], w.HANDLE
    kernel.GlobalAlloc.argtypes, kernel.GlobalAlloc.restype = [w.UINT, ctypes.c_size_t], w.HGLOBAL
    kernel.GlobalLock.argtypes, kernel.GlobalLock.restype = [w.HGLOBAL], w.LPVOID
    kernel.GlobalUnlock.argtypes = kernel.GlobalFree.argtypes = [w.HGLOBAL]
    kernel.GlobalFree.restype = w.HGLOBAL

    for _ in range(TRIES):
        if user.OpenClipboard(window):
            break
        time.sleep(0.05)
    else:
        raise OSError("a different program uses the clipboard. Try again.")
    try:
        user.EmptyClipboard()
        for kind, data in formats.items():
            number = user.RegisterClipboardFormatW(kind) if isinstance(kind, str) else kind
            block = kernel.GlobalAlloc(GMEM_MOVEABLE, len(data))
            place = kernel.GlobalLock(block) if block else None
            if not place:
                raise OSError("there is not enough memory to copy the picture.")
            ctypes.memmove(place, data, len(data))
            kernel.GlobalUnlock(block)
            if not user.SetClipboardData(number, block):
                kernel.GlobalFree(block)
                raise OSError("Windows did not take the picture.")
    finally:
        user.CloseClipboard()
