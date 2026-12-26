import entities
from conftest import asked
from conftest import log_in

from dspace_tui.entities import heading
from dspace_tui.entities import plural
from dspace_tui.entities import some_of


def words(server) -> list[str]:
    return [query["query"][0] for query in asked(server, "/search/objects") if "query" in query]


async def open_the(here, title: str) -> None:
    await here.press("2")
    await here.point("#results", title)
    await here.press("enter")


def test_names():
    assert heading("isAuthorOfPublication", "Publication") == "Authors"
    assert heading("isPublicationOfAuthor", "Person") == "Publications as author"
    assert heading("isPersonOfOrgUnit", "OrgUnit") == "People"
    assert heading("isIssueOfJournalVolume", "JournalVolume") == "Issues"
    assert heading("hasPart", "Thing") == "Has part"
    assert plural("OrgUnit") == "Organizations"
    assert plural("Study") == "Studies"
    assert plural("Essay") == "Essays"
    assert some_of("Person", 1) == "1 person"
    assert some_of("Person", 52047) == "52,047 people"


async def test_the_kinds_are_on_the_home_page_and_in_the_lists(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        assert "8 publications · 2 people" in here.text
        assert "Person  Glaciologist" in here.text
        assert "Publication  Berg, Ida; Costa, Rafael; Lind, Maja" in here.text
        assert "No author" not in here.text


async def test_the_publications_of_a_person(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        await open_the(here, "Lind, Maja")
        assert "Person" in here.text and "Glaciologist" in here.text
        assert "Publications as author  8" in here.text and "All 8…" in here.text
        assert "Organizations  1" in here.text and "Institute of Ice" in here.text
        assert "as editor" not in here.text
        # A person has no files
        assert here.app.focused.id == "related"

        await here.point("#related", "All 8")
        await here.press("enter")
        assert "Publications as author · Lind, Maja" in here.text
        assert "1-8 of 8" in here.text
        await here.press("escape")
        await here.point("#related", "Institute of Ice")
        await here.press("enter")
        assert "Organization" in here.text and "People  1" in here.text
        # The keys of the tabs still go to the search
        await here.press("escape", "slash")
        assert here.app.screen.query_one("#results").border_title == "Items"


async def test_the_authors_of_a_publication_keep_their_order(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        await open_the(here, "Ice and people")
        lines = [line for line in here.text.splitlines() if line.strip()]
        first = next(place for place, line in enumerate(lines) if "Authors  2" in line)
        assert "Costa, Rafael" in lines[first + 1] and "Lind, Maja" in lines[first + 2]
        # An editor is another item, and the other one is only a name
        assert "Linked in the metadata  1" in here.text
        assert "Institute of Ice" in here.text


async def test_a_click_on_a_value_opens_the_item_that_it_comes_from(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        await open_the(here, "Ice and people")
        await here.click_on("Costa, Rafael")
        assert here.app.screen.item.uuid == entities.RAFA
        await here.press("escape", "m")
        await here.click_on("Institute of Ice")
        assert here.app.screen.item.uuid == entities.UNIT
        await here.press("escape")
        # This one has an id that no item has
        before = here.app.screen
        await here.click_on("Nobody")
        assert here.app.screen is before


async def test_a_relation_that_is_gone(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        await open_the(here, "Ice and people")
        await here.click_on("Lind, Maja")
        assert "The server doesn't have this." in here.notices


async def test_a_repository_without_kinds_asks_for_nothing_more(server, terminal):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "Item number 25" in here.text
        assert "Related items" not in here.text
        assert not asked(server, "/entitytypes") and not words(server)
        assert here.app.focused.id == "files"


async def test_a_kind_that_the_server_does_not_have(server, terminal):
    entities.add_to(server)
    gone = {"status": 404, "error": "Not Found", "message": "It is not here"}
    server.replies["/server/api/core/entitytypes/label/Publication"] = (404, gone)
    async with terminal(server.url) as here:
        await open_the(here, "Ice and people")
        assert "Linked in the metadata  1" in here.text
        assert "Press r to try again" not in here.text


async def test_the_relations_can_fail(server, terminal):
    entities.add_to(server)
    works = server.replies["/server/api/core/entitytypes/label/Person"]
    server.replies["/server/api/core/entitytypes/label/Person"] = (500, {"status": 500, "message": "It broke"})
    async with terminal(server.url) as here:
        await open_the(here, "Lind, Maja")
        assert "Press r to try again" in here.text
        server.replies["/server/api/core/entitytypes/label/Person"] = works
        await here.press("r")
        assert "Publications as author  8" in here.text


async def test_searches_in_one_kind_with_its_own_orders(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        await here.press("2", "tab", "s")
        await here.point("OptionList", "Title")
        await here.press("enter")
        await here.point("#filters", "Person")
        await here.press("enter")
        assert "Kind of item: Person" in here.text
        assert "1-2 of 2" in here.text
        last = asked(server, "/search/objects")[-1]
        assert last["query"] == ['search.entitytype:"Person"'] and last["configuration"] == ["person"]
        # People have no title to order them by
        assert "sort" not in last
        await here.press("s")
        assert "Last name" in here.text
        await here.press("escape")

        await here.point("#filters", "Kind of item: Person")
        await here.press("enter")
        assert "1-11 of 11" in here.text
        assert "configuration" not in asked(server, "/search/objects")[-1]


async def test_a_filter_that_the_kind_does_not_have(server, terminal):
    entities.add_to(server)
    async with terminal(server.url) as here:
        await here.press("2")
        await here.point("#filters", "Costa, Rafael")
        await here.press("enter")
        await here.point("#filters", "Publication")
        await here.press("enter")
        assert "configuration" in asked(server, "/search/objects")[-1]
        await here.point("#filters", "Kind of item")
        await here.press("enter")
        assert "Authors: Costa, Rafael" in here.text


async def test_a_reviewer_sees_what_is_related(server, terminal):
    entities.add_to(server)
    server.depositing.add_review(2, "Waiting for a review")
    metadata = server.depositing.submissions["workflowitem", 2]["sections"]["describe"]
    metadata["dc.contributor.editor"] = [{"value": "Institute of Ice", "authority": entities.UNIT}]
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4")
        await here.point("#reviews", "Waiting for a review")
        await here.press("enter")
        await here.point("#related", "Institute of Ice")
        await here.press("enter")
        assert here.app.screen.item.uuid == entities.UNIT
