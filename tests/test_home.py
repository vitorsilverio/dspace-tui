from datetime import date

import pytest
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


def dates(server, always: dict[str, int], between: dict[str, int] | None = None, name: str = "dateIssued"):
    """Make the server give these periods, and others when only some years are asked for."""

    def answer(query):
        found = between if between is not None and f"f.{name}" in query else always
        facet = server.facet(name, {label: (count, label) for label, count in found.items()})
        return {"_embedded": {"facets": [facet | {"facetType": "date"}]}}

    server.replies["/server/api/discover/search/facets"] = (200, answer)


@pytest.mark.parametrize("useless", [{}, {"9600 - 9999": 1}, {"1850 - 2026": 9}])
async def test_a_wrong_date_does_not_spoil_the_chart(server, terminal, useless):
    dates(server, useless, {"2000 - 2009": 7, "2010 - 2019": 8})
    async with terminal(server.url) as here:
        assert "2000-2009" in here.text and "2010-2019" in here.text
        assert "9600-9999" not in here.text and "1850-2026" not in here.text
        assert "Last 100 years" in here.text
        years = asked(server, "/search/facets")[-1]["f.dateIssued"][0]
        assert years == f"[{date.today().year - 99} TO {date.today().year + 1}],equals"
        await here.press("w")
        words = asked(server, "/search/objects")[-1]["query"][0]
        assert words.startswith("(dateIssued:* AND -dateIssued.year:/(1[5-9]|20)[0-9][0-9]/)")
        assert here.app.screen.query_one("#query").value == words


async def test_good_dates_are_asked_for_once(server, terminal):
    dates(server, {"1960 - 1979": 2, "1980 - 1999": 1, "2000 - 2019": 6})
    async with terminal(server.url) as here:
        assert "1960-1979" in here.text
        assert len(asked(server, "/search/facets")) == 1
        assert "Wrong dates" not in here.text and "Last 100 years" not in here.text


async def test_the_dates_can_have_another_name(server, terminal):
    dates(server, {"2010 - 2019": 6, "2020 - 2026": 3}, name="published")
    async with terminal(server.url) as here:
        assert "2010-2019" in here.text


async def test_a_repository_without_dates_says_so(server, terminal):
    dates(server, {}, {})
    async with terminal(server.url) as here:
        assert "has no dates to show" in here.text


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
