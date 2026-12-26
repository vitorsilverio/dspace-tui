"""Pictures in the terminal, when the optional part that draws them is installed.

Some terminals show the picture itself, and the others colored blocks. textual-image finds out which one this is.
"""

import io
from contextlib import suppress
from importlib.util import find_spec
from typing import Any

from textual.containers import Vertical

# More than this is not a thumbnail
MOST_BYTES = 5_000_000
MOST_PIXELS = 20_000_000
# Enough for the box where they go, also with small letters
SIZE = (800, 800)


def available() -> bool:
    return find_spec("textual_image") is not None and find_spec("PIL") is not None


def prepare() -> None:
    """Ask the terminal how it shows pictures. Once the app runs, the answer would look like keys that were pressed."""
    if available():
        with suppress(Exception):
            import textual_image.widget  # noqa: F401


def read(content: bytes) -> Any | None:
    """Open a picture from the server, or None when it is not one. It takes a while, so it goes in a thread."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(content), formats=("JPEG", "PNG", "GIF", "WEBP")) as image:
            # A small file can say that it is huge, to take all the memory
            if image.width * image.height > MOST_PIXELS:
                return None
            image.thumbnail(SIZE)
            return image.convert("RGB")
    except Exception:
        # Pillow has many ways to complain about a broken file, and none of them matters here
        return None


class Picture(Vertical):
    """A place for a picture, which takes no room without one."""

    def show(self, image: Any | None) -> None:
        self.remove_children()
        self.display = image is not None
        if image is not None:
            from textual_image.widget import Image

            self.mount(Image(image))
