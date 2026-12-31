"""Pictures from files: open them safely.

A picture file can come from another person, for example inside a project. This file is the
one place where the app opens a picture file, so the same checks apply everywhere:

    - Only the picture types of the app are read (FORMATS). Pillow knows about 40 more types.
      The code for them is used less, so it has more errors, and the app does not need them.
    - A picture that would need too much memory is refused. Pillow sets the limit.
    - Each problem of a file becomes an OSError. So the callers have one error to catch, and
      a damaged picture cannot stop a job that goes on with the other files.

Author: David Libby
"""
import struct
from contextlib import contextmanager

from PIL import Image

# The types that Pillow can read here, with the names that Pillow uses. They fit the file
# extensions in project.PICTURES.
FORMATS = ("PNG", "JPEG", "BMP", "TIFF", "WEBP", "GIF")
# What Pillow raises for a picture that is damaged or too large.
ERRORS = (Image.DecompressionBombError, ValueError, SyntaxError, EOFError, OverflowError, TypeError, KeyError,
          IndexError, struct.error, MemoryError)


@contextmanager
def open_picture(source):
    """Open a picture for a "with" block. Gives the Pillow picture.

    source  the path of the file, or a file object with the data.

    Pillow reads the pixels only when they are needed, so the errors of the "with" block
    count too. Raises OSError when the picture cannot be read.
    """
    try:
        with Image.open(source, formats=FORMATS) as im:
            yield im
    except ERRORS as e:
        raise OSError(f"the picture cannot be read ({e})") from e
