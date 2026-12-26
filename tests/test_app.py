import pytest
from textual.widgets import Static

from dspace_tui.app import DSpaceTui


async def shown(address: str, press: str | None = None) -> str:
    app = DSpaceTui(address)
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        if press:
            await pilot.press(press)
            await app.workers.wait_for_complete()
        await pilot.pause()
        return str(app.query_one("#server", Static).content)


async def test_says_which_server_it_is(server):
    text = await shown(server.url)
    assert "Test repository" in text
    assert "DSpace 10.2" in text


async def test_a_name_cannot_control_the_terminal_or_the_styles(server):
    server.replies["/server/api"][1]["dspaceName"] = "\x1b]0;hacked\x07[red]Repository[/]"
    text = await shown(server.url)
    assert "]0;hacked[red]Repository[/]" in text
    assert "\x1b" not in text


@pytest.mark.parametrize(
    "reply, message",
    [
        ((404, b"<html>Not found</html>"), "answered 404"),
        ((200, b"<html>A web page</html>"), "no DSpace REST API"),
        ((200, {"something": "else"}), "no DSpace REST API"),
        ((200, []), "no DSpace REST API"),
    ],
)
async def test_explains_an_address_that_is_not_a_dspace(server, reply, message):
    server.replies["/server/api"] = reply
    assert message in await shown(server.url)


@pytest.mark.parametrize("address", ["http://127.0.0.1:1/server", "http://[", "ftp://example.org", ""])
async def test_explains_an_address_that_does_not_open(address):
    text = await shown(address)
    assert "could not be reached" in text or "no DSpace REST API" in text


async def test_connects_again(server):
    await shown(server.url, press="r")
    assert server.requests == ["/server/api", "/server/api"]
