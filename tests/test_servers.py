import json

import pytest

from dspace_tui.settings import Settings


async def test_opens_the_server_of_the_command(server, terminal):
    async with terminal(server.url) as here:
        assert "Test repository" in here.text
        assert "DSpace 10.2" in here.text


async def test_starts_by_asking_for_a_server(server, terminal):
    async with terminal(None) as here:
        assert "Address of a DSpace site" in here.text
        assert "demo.dspace.org" in here.text
        await here.type(server.url)
        await here.press("enter")
        assert "Recent submissions" in here.text


async def test_remembers_the_servers_and_nothing_secret(server, terminal, folder):
    async with terminal(server.url):
        pass
    saved = json.loads((folder / "config" / "settings.json").read_text())
    assert saved == {
        "servers": {server.url: "Test repository"},
        "theme": "dspace",
        "old_address": "page",
        "note": "",
    }
    async with terminal(None) as here:
        assert "Test repository" in here.text
        await here.press("enter")
        assert "Recent submissions" in here.text
        await here.press("c", "delete")
        assert "Test repository" not in here.text
        await here.press("escape")
        assert "Recent submissions" in here.text


async def test_changes_the_server(server, terminal):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "thesis.pdf" in here.text
        first = here.app.client
        server.replies["/server/api"][1]["dspaceName"] = "Another repository"
        await here.press("c", "enter")
        assert here.app.client is not first
        assert "Another repository" in here.text
        assert "thesis.pdf" not in here.text


async def test_remembers_the_theme(server, terminal):
    async with terminal(server.url) as here:
        here.app.theme = "nord"
        await here.settle()
    assert Settings.load().theme == "nord"
    async with terminal(server.url) as here:
        assert here.app.theme == "nord"


@pytest.mark.parametrize("text", ["", "{", "[]", '{"servers": 1, "theme": "x"}', '{"servers": {}, "theme": "gone"}'])
async def test_starts_with_broken_settings(server, terminal, folder, text):
    (folder / "config").mkdir()
    (folder / "config" / "settings.json").write_text(text)
    async with terminal(server.url) as here:
        assert "Recent submissions" in here.text
        assert here.app.theme == "dspace"


async def test_a_name_cannot_control_the_terminal_or_the_styles(server, terminal):
    server.replies["/server/api"][1]["dspaceName"] = "\x1b]0;hacked\x07[red]Repository[/]"
    async with terminal(server.url) as here:
        assert "]0;hacked[red]Repository[/]" in here.text


@pytest.mark.parametrize(
    "reply",
    [(404, b"<html>Not found</html>"), (200, b"<html>A web page</html>"), (200, {"something": "else"}), (200, [])],
)
async def test_explains_an_address_that_is_not_a_dspace(server, terminal, reply):
    server.replies["/server/api"] = reply
    async with terminal(server.url) as here:
        assert "There is no DSpace 7 or later at this address" in here.text


@pytest.mark.parametrize(
    "address, message",
    [
        ("http://127.0.0.1:1/server", "could not be reached"),
        ("http://[", "Type the address"),
        ("ftp://example.org", "Type the address"),
        ("http://example.org:port", "Invalid port"),
    ],
)
async def test_explains_an_address_that_does_not_open(terminal, address, message):
    async with terminal(address) as here:
        assert message in here.text
        assert here.app.client is None
        await here.press("tab", "tab", "escape")
        assert "Address of a DSpace site" in here.text
