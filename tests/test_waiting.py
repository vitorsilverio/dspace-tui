import csv
from contextlib import asynccontextmanager

import pytest
from conftest import log_in

from dspace_tui.sheet import plain


@pytest.fixture
def waiting(server, terminal):
    """Opens the submissions of everyone, oldest first: one that Eve has, one that nobody took and one not sent."""
    queue = server.queue
    queue.add("On water", 3)
    queue.add("On light", 400, owner="Eve Editor")
    queue.add("On sound", 40, step=None)
    server.may |= {"loginOnBehalfOf"}

    @asynccontextmanager
    async def opened(which: str = "All that waits", size=(150, 50)):
        async with terminal(server.url, size=size) as here:
            await log_in(here)
            await here.press("5")
            await here.point("#sections", "Waiting submissions")
            await here.point("#records", which)
            if which != "none":
                await here.press("enter")
            yield here

    return opened


def lines(here, selector: str) -> list[str]:
    """What a list has, two lines for each."""
    widget = here.app.screen.query_one(selector)
    options = [widget.get_option_at_index(index) for index in range(widget.option_count)]
    return [line.rstrip() for option in options for line in str(option.prompt).splitlines()]


async def manage(here, option: str) -> None:
    await here.press("e")
    await here.point("OptionList", option)
    await here.press("enter")


async def test_says_how_many_wait_for_how_long(server, terminal, waiting):
    async with terminal(server.url, size=(150, 50)) as here:
        await log_in(here)
        await here.press("5")
        await here.point("#sections", "Waiting submissions")
        found = [line.split() for line in lines(here, "#records")]
        assert [line[-1] for line in found[::2]] == ["3", "1", "1", "1"]
        assert "More than a year" in here.text
        assert "3 to 12 months" not in here.text


async def test_nothing_waits(server, terminal):
    async with terminal(server.url, size=(150, 50)) as here:
        await log_in(here)
        await here.press("5")
        await here.point("#sections", "Waiting submissions")
        assert "Nothing here yet." in here.text


async def test_old_servers_do_not_have_it(server, terminal, monkeypatch):
    monkeypatch.setattr(server, "configuration", lambda query: {"filters": [], "sortOptions": []})
    monkeypatch.setattr(server.queue, "search", lambda query: (server.items[:2], []))
    server.replies["/server/api/discover/search"] = (200, server.configuration({}))
    async with terminal(server.url, size=(150, 50)) as here:
        await log_in(here)
        await here.press("5")
        assert "Waiting submissions" not in here.text
        await here.press("3", "enter", "down")
        await manage(here, "What waits to enter it")
        assert "This version of DSpace has no list of what waits." in here.text


async def test_lists_the_oldest_first_with_who_has_it(waiting):
    async with waiting() as here:
        found = lines(here, "#results")
        assert [line.split("  ")[0] for line in found[::2]] == ["On light", "On sound", "On water"]
        assert "400 days" in found[0]
        assert found[1].startswith("● Edit: Eve Editor  Theses · Sue Submitter")
        assert found[3].startswith("○ Not sent")
        assert found[5].startswith("○ Edit: nobody took it")
        for text in ("In the review", "<sue@example.org>", "Sousa, Ana"):
            assert text in here.text


async def test_opens_with_the_age_that_was_chosen(waiting):
    async with waiting("More than a year") as here:
        assert "On light" in here.text
        assert "On water" not in here.text
        # The others stay there to choose, and take its place
        await here.point("#filters", "Less than a week")
        await here.press("enter")
        assert "On water" in here.text
        assert "On light" not in here.text
        await here.press("x")
        assert "On light" in here.text


async def test_filters_and_words(waiting):
    async with waiting() as here:
        await here.point("#filters", "Not sent")
        await here.press("enter")
        assert len(lines(here, "#results")) == 2
        await here.press("f")
        await here.type("zebra\n")
        assert "Nothing found." in here.text


async def test_opens_one(waiting):
    async with waiting() as here:
        await here.press("enter")
        assert "To the collection" in here.text
        assert "Your decision" not in here.text
        await here.press("escape")
        assert "Waiting submissions" in here.text


async def test_the_search_is_another_screen(waiting):
    async with waiting() as here:
        await here.press("slash")
        assert "Waiting submissions" not in here.text


async def test_only_what_waits_for_a_collection(server, terminal, waiting):
    async with terminal(server.url, size=(150, 50)) as here:
        await log_in(here)
        await here.press("3", "enter", "down")
        await manage(here, "What waits to enter it")
        assert "In: [red]Physics" in here.text
        assert any("supervision" in path and "scope=collection-1" in path for path in server.requests)


async def test_returns_a_review_to_the_others(server, waiting):
    async with waiting() as here:
        await manage(here, "Return to the other reviewers")
        assert server.queue.changes == [("DELETE", "workflow/claimedtasks/901", None)]
        assert "Eve Editor" not in here.text


async def test_gives_a_review_to_someone_of_the_step(server, waiting):
    async with waiting() as here:
        await here.point("#results", "On water")
        await manage(here, "Give to a reviewer")
        # Also who is in a group inside the group
        for name in ("Ann Lee", "Eve Editor", "Max Muster"):
            assert name in here.text
        await here.type("ann")
        await here.pilot.pause(0.4)
        await here.press("enter", "enter")
        assert server.queue.changes == [("POST", "workflow/claimedtasks", "ann")]
        assert "● Edit: Ann Lee" in here.text


async def test_takes_it_from_who_has_it_to_give_it(server, waiting):
    async with waiting() as here:
        await manage(here, "Give to a reviewer")
        await here.point("Finder OptionList", "Ann Lee")
        await here.press("enter")
        assert server.queue.changes == [
            ("DELETE", "workflow/claimedtasks/901", None),
            ("POST", "workflow/claimedtasks", "ann"),
        ]


async def test_nobody_acts_as_an_administrator(server, waiting):
    async with waiting() as here:
        await manage(here, "Give to a reviewer")
        await here.point("Finder OptionList", "Max Muster")
        await here.press("enter")
        # Before taking it from who has it
        assert not server.queue.changes
        assert here.notices == ["On light: The server doesn't let anyone act as Max Muster."]


async def test_without_acting_as_others_only_a_reviewer_takes_it(server, waiting):
    server.may -= {"loginOnBehalfOf"}
    async with waiting() as here:
        await manage(here, "Take for yourself")
        assert here.notices == ["You are not a reviewer in this step of the collection."]
        assert not server.queue.changes


async def test_takes_it_as_one_of_the_reviewers(server, waiting):
    server.may -= {"loginOnBehalfOf"}
    server.queue.groups["editors"].append("Jane Doe")
    async with waiting() as here:
        await here.point("#results", "On water")
        await manage(here, "Take for yourself")
        assert server.queue.changes == [("POST", "workflow/claimedtasks", None)]
        assert "● Edit: Jane Doe" in here.text


async def test_sends_back_only_after_a_yes(server, waiting):
    async with waiting() as here:
        await manage(here, "Send back to the submitter")
        await here.press("enter")
        assert not server.queue.changes
        await manage(here, "Send back to the submitter")
        await here.press("up", "enter")
        assert server.queue.changes == [("DELETE", "workflow/workflowitems/901", None)]
        assert "nobody took it" in here.text


async def test_deletes_the_marked_ones(server, waiting):
    async with waiting() as here:
        await here.press("a")
        assert "3 marked" in here.text
        await here.press("e")
        assert "Return to the other reviewers (1 of 3)" in here.text
        assert "Send back to the submitter… (2 of 3)" in here.text
        await here.point("OptionList", "Delete")
        await here.press("enter")
        for title in ("On light", "On sound", "On water"):
            assert title in here.text
        await here.press("up", "enter")
        assert server.queue.changes == [
            ("DELETE", "workflow/workflowitems/901?expunge", None),
            ("DELETE", "submission/workspaceitems/902", None),
            ("DELETE", "workflow/workflowitems/900?expunge", None),
        ]
        assert "Nothing found." in here.text


async def test_says_which_ones_were_not_done(server, waiting):
    server.queue.stuck.add(901)
    async with waiting() as here:
        await here.press("space", "space")
        assert "2 marked" in here.text
        await manage(here, "Delete")
        await here.press("up", "enter")
        assert here.notices[0] == "1 of 2"
        assert here.notices[1].startswith("On light: ")
        # Its mark stays, to try again
        assert "1 marked" in here.text
        await here.press("a", "a")
        assert "marked" not in here.text


async def test_saves_the_list(folder, waiting):
    async with waiting() as here:
        await here.press("d")
        path = folder / "waiting-submissions.csv"
        assert here.notices == [str(path)]
        with path.open(encoding="utf-8-sig", newline="") as file:
            first, *others = csv.DictReader(file)
        assert len(others) == 2
        assert first["Title"] == "On light"
        assert (first["Days"], first["Step"], first["With"]) == ("400", "Edit", "Eve Editor")
        assert first["Email of the submitter"] == "sue@example.org"


async def test_saves_only_the_marked_ones(folder, waiting):
    async with waiting() as here:
        await here.press("space", "d")
        assert len((folder / "waiting-submissions.csv").read_text().splitlines()) == 2


def test_a_title_is_never_a_formula():
    assert plain("=1+1") == "'=1+1"
    assert plain("1+1") == "1+1"


async def test_a_group_follows_a_submission(server, administered, waiting):
    number = server.queue.add("Nobody sent it", 3, step=None)
    async with waiting() as here:
        await here.point("#results", "Nobody sent it")
        await manage(here, "Who follows it")
        assert "No group follows this submission" in here.text
        await here.press("a")
        await here.settle()
        await here.point("OptionList", "Librarians")
        await here.press("enter")
        await here.point("OptionList", "see it and change it")
        await here.press("enter")
        assert "They see it and change it" in here.text
        assert list(server.queue.followed.values()) == [("librarians", "EDITOR")]
        await here.press("delete", "enter")
        assert "No group follows this submission" in here.text
    assert number not in server.queue.followed
