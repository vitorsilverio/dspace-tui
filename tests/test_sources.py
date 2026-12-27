"""Submissions that start from something, their Creative Commons license, and their values that are other items."""

import entities
import pytest
from conftest import log_in
from depositing import form_field
from depositing import value
from linking import Linking

ENTRY = {
    "id": "10.1234/tides",
    "display": "The [red] tides",
    "value": "The tides",
    "metadata": {
        "dc.title": [value("The tides")],
        "dc.contributor.author": [value("Doe, Jane"), value("Roe, Richard")],
        "dc.date.issued": [value("2021-05")],
    },
    "_links": {"self": {"href": "http://localhost/server/api/integration/externalsources/crossref/entryValues/tides"}},
}


async def import_from(here, option: str) -> None:
    await log_in(here)
    await here.press("4", "i")
    await here.point("OptionList", option)
    await here.press("enter")


async def test_starts_from_a_file(server, terminal, tmp_path):
    for name in ("many.bib", "one.bib"):
        (tmp_path / name).write_text("@article{x}")
    async with terminal(server.url) as here:
        await import_from(here, "A file of this computer")
        assert "BibTeX" in here.text
        here.app.screen.query_one("Input").value = str(tmp_path / "many.bib")
        await here.press("enter")
        assert "Submit many.bib to" in here.text
        await here.press("enter", "enter")
        assert here.notices == ["The server can't start from this file. It can only have one publication in it."]
        await here.press("i", "enter")
        here.app.screen.query_one("Input").value = str(tmp_path / "one.bib")
        await here.press("enter", "enter", "enter")
        assert "What the file says" in here.text and "one.bib" in here.text


async def test_starts_from_another_service(server, terminal):
    server.depositing.entries = [ENTRY]
    async with terminal(server.url) as here:
        await import_from(here, "Something from another service")
        assert "Crossref" in here.text and "Myservice" in here.text.replace("My service", "Myservice")
        await here.press("enter")
        assert "Type what to look for, and press enter." in here.text
        await here.press("enter")
        await here.type("tide")
        await here.pilot.pause(0.4)
        await here.settle()
        # Another service doesn't get every letter
        assert server.depositing.asked == []
        await here.press("enter")
        assert server.depositing.asked == [("crossref", "tide")]
        assert "The [red] tides  Doe, Jane; Roe, Richard · 2021" in here.text
        # The same words don't ask again
        await here.press("enter", "enter")
        assert "Submit The [red] tides to" in here.text
        await here.press("enter", "enter")
        assert server.depositing.asked[1:] == [("start", "tides")]
        assert "What the service says" in here.text
        await here.press("escape")
        assert "What the service says" in here.text


async def test_the_services_of_a_kind(server, terminal):
    server.depositing.sources = {"Person": ["orcid"], "Publication": ["pubmed"]}
    async with terminal(server.url) as here:
        await import_from(here, "People from another service")
        assert "ORCID" in here.text and "PubMed" not in here.text


# Creative Commons


@pytest.fixture
def form(server, terminal):
    """Opens a submission in the app."""
    from contextlib import asynccontextmanager

    submission = server.depositing.add(1, dc_title="On light")

    @asynccontextmanager
    async def opened():
        async with terminal(server.url, size=(150, 50)) as here:
            await log_in(here)
            await here.press("4", "enter")
            here.sections = submission["sections"]
            yield here

    return opened


async def test_chooses_a_license_for_the_readers(form):
    async with form() as here:
        await here.point("#form", "License for the readers")
        await here.press("enter", "enter")
        assert "Allow commercial uses of your work?" in here.text and "No" in here.text
        await here.press("down", "enter")
        # The question with one answer doesn't show, and the one without a text has a readable name
        assert "Extra" in here.text and "Where" not in here.text
        await here.press("enter")
        assert here.sections["cc"]["uri"] == "https://creativecommons.org/standard/n-a-us"
        assert "License standard" in here.text
        await here.press("enter")
        await here.point("OptionList", "CC0")
        await here.press("enter")
        assert here.sections["cc"]["uri"] == "https://creativecommons.org/zero/"
        await here.press("enter")
        await here.point("OptionList", "No Creative Commons license")
        await here.press("enter")
        assert "uri" not in here.sections["cc"]


async def test_a_server_that_can_not_reach_creative_commons(server, form):
    server.depositing.licenses = []
    async with form() as here:
        await here.point("#form", "License for the readers")
        await here.press("enter")
        assert here.notices == ["The server has no Creative Commons licenses to choose from now."]


# Values that are other items


@pytest.fixture
def linking(server, managed) -> Linking:
    entities.add_to(server)
    server.depositing.kind = "Publication"
    server.linking.has_kinds = True
    author = {"relationshipType": "isAuthorOfPublication"}
    editor = {"relationshipType": "isEditorOfPublication"}
    server.depositing.fields = [
        form_field("Author", "dc.contributor.author", repeatable=True, selectableRelationship=author),
        form_field("Title", "dc.title", mandatory=True),
        form_field("Editor", selectableRelationship=editor),
    ]
    return server.linking


async def choose_person(here, name: str) -> None:
    await here.press("ctrl+l")
    await here.point("OptionList", name)
    await here.press("enter")


async def test_the_authors_can_be_people_of_the_repository(form, linking):
    async with form() as here:
        await here.press("enter")
        await here.type("Berg, Ida")
        await choose_person(here, "Lind, Maja")
        await choose_person(here, "Costa, Rafael")
        assert linking.relationships == []
        await here.press("ctrl+s")
        assert [one["right"] for one in linking.relationships] == [entities.MAJA, entities.RAFA]
        found = here.sections["describe"]["dc.contributor.author"]
        authors = [(one["value"], one.get("authority")) for one in found]
        assert authors == [("Berg, Ida", None), ("Lind, Maja", "virtual::1"), ("Costa, Rafael", "virtual::2")]
        assert "Berg, Ida; Lind, Maja; Costa, Rafael" in here.text

        # Another order, and one of them less
        await here.press("enter")
        here.app.screen.query_one("TextArea").text = "Costa, Rafael\nBerg, Ida"
        await here.press("ctrl+s")
        assert linking.removed == [(1, "none")]
        found = here.sections["describe"]["dc.contributor.author"]
        assert [one["value"] for one in found] == ["Costa, Rafael", "Berg, Ida"]
        assert found[0]["authority"] == "virtual::2"
        await here.press("enter")
        here.app.screen.query_one("TextArea").text = ""
        await here.press("ctrl+s")
        assert linking.relationships == [] and "dc.contributor.author" not in here.sections["describe"]


async def test_two_people_with_the_same_name(server, form, linking):
    maja, rafa = server.items[0]["metadata"], server.items[1]["metadata"]
    rafa["person.familyName"], rafa["person.givenName"] = maja["person.familyName"], maja["person.givenName"]
    async with form() as here:
        await here.press("enter", "ctrl+l", "enter", "enter", "ctrl+l")
        await here.press("enter", "down", "enter")
        assert "Lind, Maja\n" in here.app.screen.query_one("TextArea").text + "\n"
        assert here.app.screen.query_one("TextArea").text == "Lind, Maja\nLind, Maja [2]"
        await here.press("ctrl+s")
        assert {one["right"] for one in linking.relationships} == {entities.MAJA, entities.RAFA}
        assert [one["value"] for one in here.sections["describe"]["dc.contributor.author"]] == ["Lind, Maja"] * 2


async def test_goes_on_after_a_link_that_failed(server, form, linking):
    async with form() as here:
        await here.press("enter")
        await choose_person(here, "Lind, Maja")
        server.broken.add("/server/api/submission/workspaceitems/1")
        await here.press("ctrl+s")
        assert "It broke" in here.text
        server.broken.clear()
        await here.press("ctrl+s")
        # The relationship of the first time is there already
        assert len(linking.relationships) == 1
        assert "Lind, Maja" in here.text and here.app.screen.query("#form")


async def test_a_field_that_only_takes_items(form, linking):
    async with form() as here:
        await here.point("#form", "Editor")
        await here.press("enter")
        assert "Nothing is related to this item yet." in here.text
        await here.press("a")
        assert "Editors" in here.text and "Authors" not in here.text
        await here.press("enter", "enter", "enter")
        assert [one["kind"] for one in linking.relationships] == [1]


async def test_a_repository_without_items_for_the_field(server, form, linking):
    server.depositing.kind = "OrgUnit"
    async with form() as here:
        await here.press("enter", "ctrl+l")
        assert "The repository has no items for this field." in here.text
