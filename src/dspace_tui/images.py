"""Pictures in the terminal, when the optional part that draws them is installed.

Some terminals show the picture itself, and the others colored blocks. textual-image finds out which one this is.
"""

import asyncio
import io
import sys
from contextlib import suppress
from importlib.util import find_spec
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceBitstream
from textual.containers import Vertical
from textual.widgets import Static

# More than this is not a thumbnail
MOST_BYTES = 5_000_000
MOST_PIXELS = 20_000_000
# Enough for the box where they go, also with small letters
SIZE = (800, 800)


def available() -> bool:
    return find_spec("textual_image") is not None and find_spec("PIL") is not None


def how_to_install() -> str:
    """What to say in the place of a picture, or nothing where the optional part can't be installed."""
    if available() or sys.version_info < (3, 12):
        return ""
    # Installing again without the other parts would take them out
    parts = "browser,images" if find_spec("playwright") else "images"
    return f'To see the picture here:\npipx install --force "dspace-tui[{parts}]"'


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


async def fetch(client: AsyncDSpaceClient, file: DSpaceBitstream | None) -> Any | None:
    """The picture in a file of the repository, if it is a small one."""
    if file is None or (file.sizeBytes or 0) > MOST_BYTES:
        return None
    return await asyncio.to_thread(read, await client.get_bitstream_content(file))


class Picture(Vertical):
    """A place for a picture, which takes no room without one."""

    def show(self, image: Any | None) -> None:
        self.remove_children()
        self.display = image is not None
        if image is not None:
            from textual_image.widget import Image

            self.mount(Image(image))

    def say(self, text: str) -> None:
        """A sentence in the place of the picture."""
        self.remove_children()
        self.display = bool(text)
        self.mount(Static(text, markup=False))
