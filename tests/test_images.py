import io

import pytest
from conftest import asked

from dspace_tui import images

pytest.importorskip("textual_image")
from PIL import Image  # noqa: E402


def a_picture(kind: str = "PNG", size: tuple[int, int] = (300, 400)) -> bytes:
    content = io.BytesIO()
    Image.new("RGB", size, "orange").save(content, kind)
    return content.getvalue()


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "GIF", "WEBP"])
def test_reads_a_picture(kind):
    assert images.read(a_picture(kind)).size == (300, 400)


def test_makes_a_large_one_smaller():
    assert images.read(a_picture(size=(1600, 2000))).size == (640, 800)


@pytest.mark.parametrize("content", [b"", b"<svg></svg>", a_picture()[:60], a_picture("BMP")])
def test_what_is_not_a_picture(content):
    assert images.read(content) is None


def test_a_small_file_that_would_take_all_the_memory(monkeypatch):
    monkeypatch.setattr(images, "MOST_PIXELS", 1000)
    assert images.read(a_picture()) is None


@pytest.fixture
def thumbnail(server):
    """An item with a thumbnail in the simulated server."""
    core = "/server/api/core"
    file = {"id": "small", "uuid": "small", "name": "thesis.pdf.jpg", "type": "bitstream", "sizeBytes": 900}
    file["metadata"] = {}
    server.replies[f"{core}/items/item-25/thumbnail"] = (200, file)
    server.replies[f"{core}/bitstreams/small/content"] = (200, a_picture())
    return file


async def test_shows_the_thumbnail_of_an_item(server, terminal, thumbnail):
    async with terminal(server.url) as here:
        await here.press("enter")
        picture = here.app.screen.query_one("#thumbnail")
        assert picture.display
        assert 0 < picture.size.height <= 16
        # The files are still there
        assert "thesis.pdf" in here.text
        await here.press("r")
        assert len(picture.children) == 1


async def test_an_item_without_a_thumbnail(server, terminal):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert not here.app.screen.query_one("#thumbnail").display
        assert not here.notices


async def test_a_thumbnail_that_is_too_large(server, terminal, thumbnail):
    thumbnail["sizeBytes"] = images.MOST_BYTES + 1
    async with terminal(server.url) as here:
        await here.press("enter")
        assert not here.app.screen.query_one("#thumbnail").display
        assert not asked(server, "/bitstreams/small/content")


async def test_without_the_optional_part_it_says_once_how_to_have_it(server, terminal, thumbnail, monkeypatch):
    monkeypatch.setattr(images, "available", lambda: False)
    monkeypatch.setattr(images.sys, "version_info", (3, 12))
    monkeypatch.setattr(images, "find_spec", lambda name: None)
    server.replies["/server/api/core/items/item-24/thumbnail"] = (200, thumbnail)
    async with terminal(server.url) as here:
        await here.press("enter")
        text = " ".join(here.text.split())
        assert "To see the picture here:" in text
        assert '"dspace-tui[images]"' in text
        assert not asked(server, "/bitstreams/small/content")
        await here.press("r")
        assert "To see the picture here:" in here.text
        await here.press("escape", "down", "enter")
        assert "To see the picture here:" not in here.text


def test_the_command_keeps_the_other_parts(monkeypatch):
    monkeypatch.setattr(images, "available", lambda: False)
    monkeypatch.setattr(images.sys, "version_info", (3, 12))
    monkeypatch.setattr(images, "find_spec", lambda name: name == "playwright")
    assert "dspace-tui[browser,images]" in images.how_to_install()


async def test_without_the_optional_part_nor_a_python_for_it(server, terminal, thumbnail, monkeypatch):
    monkeypatch.setattr(images, "available", lambda: False)
    monkeypatch.setattr(images.sys, "version_info", (3, 11))
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "thesis.pdf" in here.text
        assert not asked(server, "/items/item-25/thumbnail")
