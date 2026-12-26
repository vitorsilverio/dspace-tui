import asyncio
import threading

import pytest

from dspace_tui import connection
from dspace_tui.text import clean


async def test_without_a_scheme_the_address_is_https(monkeypatch):
    monkeypatch.setattr(connection, "DSpaceClient", lambda address, timeout: address)
    assert await connection.connect(" demo.dspace.org/server ") == "https://demo.dspace.org/server"
    assert await connection.connect("http://localhost:8080/server") == "http://localhost:8080/server"


async def test_an_error_in_the_background_comes_back():
    with pytest.raises(ZeroDivisionError):
        await connection.in_background(lambda: 1 / 0)


async def test_an_answer_that_nobody_waits_for_is_dropped():
    release = threading.Event()
    task = asyncio.create_task(connection.in_background(release.wait))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.sleep(0.05)


@pytest.mark.parametrize(
    "text, expected",
    [("Ação\n\tnova", "Ação\n\tnova"), ("a\x1b[2Jb\x9bc\r", "a[2Jbc"), (None, ""), ("日本語", "日本語")],
)
def test_clean(text, expected):
    assert clean(text) == expected
