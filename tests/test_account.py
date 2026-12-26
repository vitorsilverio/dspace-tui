import time

import pytest
from conftest import asked

from dspace_tui.account import is_safe


async def log_in(here, password: str = "secret") -> None:
    await here.press("l")
    await here.type("jane@example.org")
    await here.press("enter")
    await here.type(password)
    await here.press("enter")


async def test_logs_in_with_a_password(server, terminal, folder):
    async with terminal(server.url) as here:
        assert "not logged in" in here.text
        await log_in(here)
        assert "● Jane Doe" in here.text
        await here.press("l")
        for text in ("jane@example.org", "Librarians", "Administer the whole repository", "Submit items"):
            assert text in here.text
        assert "Manage groups" not in here.text
        await here.press("escape", "3")
        assert "● Jane Doe" in here.text
    # Nothing of the login is kept
    saved = (folder / "config" / "settings.json").read_text()
    assert "secret" not in saved and "jane" not in saved


async def test_the_password_is_not_shown(server, terminal):
    async with terminal(server.url) as here:
        await here.press("l", "tab")
        await here.type("secret")
        assert "secret" not in here.text
        assert "••••••" in here.text


async def test_a_wrong_password_changes_nothing(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here, password="wrong")
        assert "The server did not accept the login." in here.text
        assert here.app.session is None
        await here.type("secret")
        await here.press("enter")
        assert "● Jane Doe" in here.text


async def test_the_screens_show_what_the_login_allows(server, terminal):
    files = "/server/api/core/items/item-25/bundles"
    server.private.add(files)
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "Press l to log in." in here.text
        await log_in(here)
        assert "thesis.pdf" in here.text


async def test_logs_out_only_here(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("l", "enter")
        assert "not logged in" in here.text
        assert not asked(server, "/authn/logout")
        assert server.tokens


async def test_logs_out_everywhere(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("l", "down", "enter")
        assert "not logged in" in here.text
        assert not server.tokens


async def test_a_login_that_runs_out(server, terminal, monkeypatch):
    async with terminal(server.url) as here:
        await log_in(here)
        now = time.time()
        monkeypatch.setattr("time.time", lambda: now + 3600)
        await here.press("r")
        assert "not logged in" in here.text
        assert here.notices == ["Your login ran out. Press l to log in again."]
        # What is public is still there
        assert "Item number 25" in here.text


async def test_a_login_that_was_ended_somewhere_else(server, terminal):
    server.private.add("/server/api/core/items/item-25/bundles")
    async with terminal(server.url) as here:
        await log_in(here)
        server.tokens.clear()
        await here.press("enter")
        assert here.notices == ["Your login ran out. Press l to log in again."]
        assert "Press l to log in." in here.text


async def test_changing_the_server_ends_the_login(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("c", "enter")
        assert "not logged in" in here.text


BROWSER = 'password realm="DSpace REST API", orcid realm="DSpace REST API", location="https://orcid.org/oauth"'


async def test_logs_in_through_the_browser(server, terminal, monkeypatch):
    server.login_methods = BROWSER

    async def in_browser(client, method):
        assert method == "orcid"
        await client.login("jane@example.org", "secret")

    monkeypatch.setattr("dspace.AsyncDSpaceClient.login_with_browser", in_browser)
    async with terminal(server.url) as here:
        await here.press("l")
        assert "ORCID" in here.text
        await here.press("tab", "tab", "down", "enter")
        assert "● Jane Doe" in here.text


async def test_the_login_in_the_browser_needs_another_part(server, terminal, monkeypatch):
    server.login_methods = 'saml realm="DSpace REST API", location="https://example.org/saml"'

    async def in_browser(client, method):
        raise ImportError

    monkeypatch.setattr("dspace.AsyncDSpaceClient.login_with_browser", in_browser)
    async with terminal(server.url) as here:
        await here.press("l")
        assert "Password" not in here.text
        await here.press("down", "enter")
        assert "dspace-tui[browser]" in here.text


async def test_giving_up_a_login(server, terminal, monkeypatch):
    async with terminal(server.url) as here:
        await here.press("l")
        await here.type("jane@example.org")
        await here.press("enter")
        await here.type("secret")
        server.ready.clear()
        await here.pilot.press("enter")
        await here.press("escape")
        server.ready.set()
        await here.pilot.pause(0.3)
        assert here.app.session is None
        assert "not logged in" in here.text


async def test_a_server_without_a_way_to_log_in(server, terminal):
    server.login_methods = 'ip realm="DSpace REST API"'
    async with terminal(server.url) as here:
        await here.press("l")
        assert "no way to log in from here" in here.text


@pytest.mark.parametrize(
    "address, safe",
    [("https://example.org", True), ("http://example.org", False), ("http://localhost:8080/server", True)],
)
def test_knows_when_others_can_read_a_password(address, safe):
    assert is_safe(address) is safe


async def test_warns_when_others_can_read_the_password(server, terminal):
    async with terminal(server.url) as here:
        await here.press("l")
        assert "others on the way" not in here.text
        await here.press("escape")
        here.app.address = "http://example.org/server"
        await here.press("l")
        assert "others on the way" in here.text
