from contextlib import asynccontextmanager

import pytest
from conftest import log_in


@pytest.fixture
def review(server, terminal):
    """Opens a review in the app."""

    @asynccontextmanager
    async def opened(taken: bool = True):
        server.depositing.add_review(7, "On light", taken=taken)
        async with terminal(server.url, size=(150, 50)) as here:
            await log_in(here)
            await here.press("4")
            await here.point("#reviews", "On light")
            await here.press("enter")
            yield here

    return opened


async def decide(here, option: str) -> None:
    await here.point("#actions", option)
    await here.press("enter")


async def test_takes_a_review(server, review):
    async with review(taken=False) as here:
        assert "Take this review" in here.text
        assert "Approve" not in here.text
        assert "thesis.pdf" in here.text
        assert "Physics papers" in here.text
        await decide(here, "Take")
        assert ("claimedtask", 7) in server.depositing.tasks
        for text in ("Approve", "Reject", "Edit", "Give it back"):
            assert text in here.text


async def test_someone_else_took_it_first(server, review):
    async with review(taken=False) as here:
        server.broken.add("/server/api/workflow/claimedtasks")
        await decide(here, "Take")
        assert here.notices == ["The server answered 500: It broke"]


async def test_approves_after_a_yes(server, review):
    async with review() as here:
        await decide(here, "Approve")
        assert "It goes to the next step" in here.text
        assert not server.depositing.decisions
        await here.press("enter")
        assert server.depositing.decisions == [{"submit_approve": ["true"]}]
        assert "No reviews wait for you." in here.text


async def test_rejects_with_a_reason(server, review):
    async with review() as here:
        await decide(here, "Reject")
        await here.press("ctrl+s")
        assert "Write something first." in here.text
        await here.type("Add the data")
        await here.press("ctrl+s")
        assert server.depositing.decisions == [{"submit_reject": ["true"], "reason": ["Add the data"]}]
        assert "No reviews wait for you." in here.text


async def test_gives_it_back(server, review):
    async with review() as here:
        await decide(here, "Give it back")
        assert ("pooltask", 7) in server.depositing.tasks
        assert "Waits for someone" in here.text


async def test_edits_it(server, review):
    async with review() as here:
        await decide(here, "Edit")
        assert "In the review." in here.text
        await here.press("ctrl+s")
        assert "Send this submission" not in here.text
        await here.point("#form", "Title")
        await here.press("enter")
        await here.type(" and shadow")
        await here.press("enter", "escape")
        assert "On light and shadow" in here.text
        assert "Your decision" in here.text


async def test_only_offers_what_the_step_has(server, review):
    server.depositing.options = ["submit_approve", "submit_magic"]
    async with review() as here:
        assert "Reject" not in here.text
        assert "Only in the web interface" in here.text
        await decide(here, "Submit magic")
        assert not server.depositing.decisions


async def test_rates_it(server, review):
    server.depositing.options = ["submit_score"]
    server.depositing.info = {"maxValue": 5, "descriptionRequired": True}
    async with review() as here:
        await decide(here, "Rate")
        await here.press("down", "enter")
        assert "Rate 4 of 5" in here.text
        await here.type("Clear")
        await here.press("ctrl+s")
        assert server.depositing.decisions == [{"submit_score": ["true"], "score": ["4"], "review": ["Clear"]}]


async def test_chooses_the_reviewer(server, review):
    server.depositing.options = ["submit_select_reviewer"]
    server.depositing.info = {"group": "reviewers"}
    person = dict(server.replies["/server/api/eperson/epersons/jane"][1])
    page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": 1}
    found = {"_embedded": {"epersons": [person]}, "_links": {}, "page": page}
    server.replies["/server/api/eperson/groups/reviewers/epersons"] = (200, found)
    async with review() as here:
        await decide(here, "Choose the reviewer")
        assert "Jane Doe  jane@example.org" in here.text
        await here.press("enter", "enter")
        assert server.depositing.decisions == [{"submit_select_reviewer": ["true"], "eperson": ["jane"]}]


async def test_downloads_a_file_of_the_review(review, folder):
    async with review() as here:
        here.app.screen.query_one("#files").focus()
        await here.press("d")
        assert (folder / "thesis.pdf").exists()
        # It has no page yet
        assert "Browser" not in here.text


async def test_who_submitted_it_only_looks(server, terminal):
    server.depositing.add(7, "workflowitem", dc_title="On light")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "enter")
        assert "thesis.pdf" in here.text
        assert "Your decision" not in here.text
