from types import SimpleNamespace

import pytest
from conftest import asked
from conftest import log_in

from dspace_tui.mine import find_reviews


async def test_only_who_is_logged_in_has_the_tab(server, terminal):
    async with terminal(server.url) as here:
        assert "My DSpace" not in here.text
        await here.press("4")
        assert "Log in to Test repository" in here.text
        await here.press("escape")
        await log_in(here)
        assert "4 My DSpace" in here.text


async def test_shows_the_submissions_and_the_reviews(server, terminal):
    server.depositing.add(1, dc_title="Half done")
    server.depositing.add_review(2, "Waiting for a review")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        for text in ("Half done", "Not sent, 2 missing", "In review", "Item number 01", "In the repository"):
            assert text in here.text
        assert "Waits for someone" in here.text


async def test_without_anything(server, terminal):
    server.items = []
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        assert "You have no submissions yet." in here.text
        assert "No reviews wait for you." in here.text


async def test_who_may_not_submit_does_not_see_how(server, terminal):
    server.may = set()
    server.items = []
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        assert "Your submissions" not in here.text
        assert "New submission" not in here.text
        await here.press("a")
        assert "Submit to" not in here.text
        assert "No reviews wait for you." in here.text


async def test_asks_again_when_the_server_gives_another_form(server, terminal):
    server.depositing.add(1, dc_title="Half done")
    server.depositing.mixed_up = 2
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "enter")
        assert "Title" in here.text and "Wrong" not in here.text


async def test_starts_a_submission(server, terminal):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "a")
        assert "[red]Physics" in here.text
        await here.type("zzz")
        await here.pilot.pause(0.4)
        await here.settle()
        assert "Nothing here with this name." in here.text
        await here.press("backspace", "backspace", "backspace")
        await here.pilot.pause(0.4)
        await here.settle()
        await here.press("enter", "enter")
        assert "3 things are missing" in here.text
        await here.press("escape")
        assert "Not sent, 3 missing" in here.text


async def test_deletes_a_submission_only_after_a_yes(server, terminal):
    server.depositing.add(1, dc_title="Half done")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "delete")
        assert "Its files are deleted too" in here.text
        # The answer that loses nothing is the first
        await here.press("enter")
        assert server.depositing.submissions
        await here.press("delete", "up", "enter")
        assert not server.depositing.submissions
        assert "Half done" not in here.text


async def test_what_was_sent_can_not_be_deleted(server, terminal):
    server.depositing.add(1, "workflowitem", dc_title="Sent")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "delete")
        assert "Delete this submission" not in here.text


async def test_an_index_with_what_is_gone(server, terminal):
    server.depositing.add(1, dc_title="Half done")
    # DSpace answers without the object when its index is behind
    path = "/server/api/discover/search/objects"
    search = server.replies[path][1]

    def with_a_gap(query):
        answer = search(query)
        if "configuration" in query:
            found = answer["_embedded"]["searchResult"]["_embedded"]["objects"]
            found.append({"hitHighlights": None, "_embedded": {}})
        return answer

    server.replies[path] = (200, with_a_gap)
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        assert "Half done" in here.text


async def test_the_next_person_does_not_see_the_submissions(server, terminal):
    server.depositing.add(1, dc_title="Half done")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "enter")
        assert "Half done" in here.text
        await here.press("l", "enter")
        assert "Half done" not in here.text
        assert "Recent submissions" in here.text
        assert "My DSpace" not in here.text
        await log_in(here)
        await here.press("4")
        # The list, and not the submission that was open
        assert "Your submissions" in here.text


async def test_a_login_that_runs_out_keeps_what_was_written(server, terminal):
    server.depositing.add(1, dc_title="Half done")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "enter")
        await here.point("#form", "Abstract")
        await here.press("enter")
        await here.type("A long text")
        server.tokens.clear()
        await here.press("ctrl+s")
        assert "Log in to Test repository" in here.text
        await here.type("jane@example.org")
        await here.press("enter")
        await here.type("secret")
        await here.press("enter")
        assert "A long text" in here.text
        await here.press("ctrl+s")
        assert server.depositing.submissions["workspaceitem", 1]["sections"]["describe"]["dc.description.abstract"]
        assert "● Jane Doe" in here.text


async def test_more_reviews_than_fit(server, terminal):
    for number in range(1, 13):
        server.depositing.add_review(number, f"Review {number:02}", taken=number == 12)
    server.items = []
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        here.app.screen.query_one("#reviews").focus()
        assert "1-10 of 12" in here.text
        assert "You are reviewing it" in here.text
        await here.press("n")
        assert "11-12 of 12" in here.text
        assert "Review 11" in here.text


@pytest.mark.parametrize("claimed", [0, 1, 3, 10, 13, 20])
@pytest.mark.parametrize("pool", [0, 1, 7, 10, 25])
async def test_the_reviews_that_were_taken_come_first(claimed, pool):
    def page(tasks, number, size):
        pages = SimpleNamespace(number=number, totalPages=-(-len(tasks) // size), totalElements=len(tasks))
        return SimpleNamespace(objects=tasks[number * size : (number + 1) * size], page=pages)

    mine, free = [f"mine {number}" for number in range(claimed)], [f"free {number}" for number in range(pool)]

    class Client:
        async def get_claimed_tasks(self, user, size):
            return page(mine, 0, size)

        async def get_pool_tasks(self, user, **options):
            return page(free, options["page"], options["size"])

        async def iterate(self, first):
            for task in first.objects:
                yield task

    client = Client()
    everything = mine + free
    for number in range(5):
        expected = (everything[number * 10 : number * 10 + 10], len(everything))
        assert await find_reviews(client, "jane", number, 10) == expected


async def test_asks_for_no_submissions_without_a_login(server, terminal):
    async with terminal(server.url):
        assert not [query for query in asked(server, "/search/objects") if "configuration" in query]


async def test_the_submissions_that_a_group_follows(server, terminal):
    # An administrator has them in the administration
    server.may = {"canSubmit"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        assert "Submissions that you follow" not in here.text
        server.depositing.followed.append(server.depositing.add(5, dc_title="Of a student"))
        await here.press("r")
        assert "Submissions that you follow" in here.text
        here.app.screen.query_one("#followed").focus()
        await here.press("enter")
        assert "2 things are missing" in here.text
        assert "Of a student" in here.text
