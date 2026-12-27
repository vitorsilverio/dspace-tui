"""Using the app as someone else."""

import time

import pytest
from conftest import log_in

RITA = "rita-reader"


@pytest.fixture
def server(server, administered):
    server.may |= {"loginOnBehalfOf"}
    server.others[RITA] = {"canSubmit"}
    return server


def top(here) -> str:
    return here.text.split("\n")[0]


async def act_as_rita(here) -> None:
    """From the account window."""
    await here.press("l")
    await here.point("OptionList", "Act as someone else")
    await here.press("enter")
    await here.type("rita")
    await here.pilot.pause(0.4)
    await here.press("enter", "enter")
    assert "You see and do everything as Rita Reader" in here.text
    await here.press("enter")


async def test_everything_is_asked_as_the_other_person(server, terminal, folder):
    async with terminal(server.url) as here:
        await log_in(here)
        assert "5 Admin" in top(here)
        server.behalf.clear()
        await act_as_rita(here)
        assert "Acting as Rita Reader" in top(here) and "Back to you" in here.text
        # She administers nothing
        assert "5 Admin" not in top(here) and "4 My DSpace" in top(here)
        assert here.app.tab == "home"
        since = next(i for i, (_, path, who) in enumerate(server.behalf) if who == RITA)
        assert {who for _, path, who in server.behalf[since:]} == {RITA}

        server.behalf.clear()
        await here.press("enter")
        await here.press("d", "escape", "4", "a", "enter", "enter", "escape", "2", "3")
        await here.pilot.pause(0.3)
        assert (folder / "thesis.pdf").exists()
        assert ("POST", "/server/api/submission/workspaceitems", RITA) in server.behalf
        assert {who for *_, who in server.behalf} == {RITA}

        # Going back opens her page, to change something and try again
        server.behalf.clear()
        await here.press("ctrl+b")
        assert "● Jane Doe" in top(here) and "5 Admin" in top(here)
        assert "Person: Rita Reader" in here.text and "Back to you" not in here.text
        await here.press("1", "2", "3", "4")
        assert {who for *_, who in server.behalf} == {None}


async def test_from_the_page_of_the_person(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("5", "tab")
        await here.point("#records", "Rita Reader")
        await here.press("enter")
        assert "Act as them" in here.text
        await here.press("o", "down", "enter")
        assert "Acting as" not in here.text
        await here.press("o", "enter")
        assert "Acting as Rita Reader" in top(here)
        # There is nothing to end the sessions of that person
        await here.press("l")
        assert "You are acting as" in here.text and "Log out" not in here.text
        assert "Go on as Jane Doe" in here.text
        await here.press("enter")
        assert "● Jane Doe" in top(here)


async def test_what_was_being_changed_goes_on_as_who_started_it(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        await act_as_rita(here)
        await here.press("4", "a", "enter")
        server.behalf.clear()
        server.ready.clear()
        await here.pilot.press("enter")
        await here.pilot.pause(0.1)
        await here.pilot.press("escape")
        await here.pilot.press("ctrl+b")
        await here.pilot.pause(0.1)
        server.ready.set()
        await here.settle()
        posts = [who for method, _, who in server.behalf if method == "POST"]
        assert posts == [RITA]
        assert "● Jane Doe" in top(here)


async def test_only_when_the_server_lets(server, terminal):
    server.may -= {"loginOnBehalfOf"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("l")
        assert "Log out here" in here.text and "Act as" not in here.text
        await here.press("escape", "5")
        await here.point("#records", "Rita Reader")
        await here.press("enter")
        assert "New password" in here.text and "Act as them" not in here.text
        await here.press("o", "ctrl+b")
        assert "● Jane Doe" in top(here)


async def test_a_refusal(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        server.queue.administrators.add(RITA)
        await act_as_rita(here)
        assert here.notices == ["The server doesn't let you act as this person. Nobody can act as an administrator."]
        assert "● Jane Doe" in top(here)


async def test_a_login_that_runs_out_meanwhile(server, terminal, monkeypatch):
    async with terminal(server.url) as here:
        await log_in(here)
        await act_as_rita(here)
        now = time.time()
        monkeypatch.setattr("time.time", lambda: now + 3600)
        await here.press("r")
        assert "not logged in" in top(here) and here.app.myself is None
        monkeypatch.undo()
        server.behalf.clear()
        await log_in(here)
        assert "● Jane Doe" in top(here)
        assert {who for *_, who in server.behalf} == {None}
