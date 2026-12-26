from conftest import an_item
from conftest import asked

from dspace_tui.app import DSpaceTui


async def test_shows_the_last_submissions_first(server, terminal):
    async with terminal(server.url) as here:
        lines = [line for line in here.text.splitlines() if "Item number" in line]
        assert "Item number 25" in lines[0] and "2026-01-25" in lines[0]
        assert "Item number 24" in lines[1]
        assert "Roe, Richard; Doe, Jane · Thesis" in here.text
        assert "1-20 of 25" in here.text


async def test_shows_what_is_in_the_repository(server, terminal):
    async with terminal(server.url) as here:
        assert "25 items   1 collections   2 communities" in here.text
        assert "2000-2009" in here.text
        assert "2020-2029" in here.text
        assert "Doe, Jane" in here.text


async def test_goes_through_the_pages(server, terminal):
    async with terminal(server.url) as here:
        await here.press("n")
        assert "21-25 of 25" in here.text
        assert "Item number 01" in here.text
        await here.press("n")
        assert "21-25 of 25" in here.text
        await here.press("p", "p")
        assert "1-20 of 25" in here.text


async def test_the_keys_of_the_list_are_in_the_footer(server, terminal):
    async with terminal(server.url) as here:
        assert "Next" in here.text.splitlines()[-1]


async def test_an_author_leads_to_their_items(server, terminal):
    async with terminal(server.url) as here:
        here.app.screen.query_one("#authors").focus()
        await here.press("down", "down", "enter")
        assert "Authors: Roe, Richard" in here.text
        assert "1-12 of 12" in here.text
        # The tab asks for everything when it opens, and that request can arrive at the same time
        assert ["Roe, Richard,equals"] in [query.get("f.author") for query in asked(server, "/search/objects")]


async def test_an_empty_repository(server, terminal):
    server.items.clear()
    async with terminal(server.url) as here:
        assert "This repository has no items yet." in here.text
        assert "0 items" in here.text


async def test_a_problem_is_a_sentence_and_can_be_tried_again(server, terminal):
    works = server.replies.pop("/server/api/discover/search/objects")
    async with terminal(server.url) as here:
        assert "The server doesn't have this." in here.text
        server.replies["/server/api/discover/search/objects"] = works
        await here.press("r")
        assert "Item number 25" in here.text


async def test_an_answer_that_makes_no_sense(server, terminal):
    server.replies["/server/api/discover/search/objects"] = (200, {"_embedded": {"searchResult": {"page": 1}}})
    async with terminal(server.url) as here:
        assert "does not understand" in here.text


async def test_works_while_the_server_is_slow(server):
    server.ready.clear()
    app = DSpaceTui(server.url)
    async with app.run_test(size=(150, 45)) as pilot:
        while app.client is None:
            await pilot.pause(0.01)
        await pilot.press("3")
        await pilot.pause()
        assert app.tab == "communities"
    # And it can be closed before the answers come, without an error


async def test_text_that_is_not_simple(server, terminal):
    server.items = [
        an_item(1, dc_title=["[bold]日本語のとても長い題名 " + "長い" * 80]),
        an_item(2, dc_title=["\x1b[2JClear"], dc_contributor_author=[]),
    ]
    async with terminal(server.url, size=(80, 24)) as here:
        assert "[bold]日本語" in here.text
        assert "[2JClear" in here.text
        assert "…" in here.text
