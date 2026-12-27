"""Versions, relationships, other collections, logos and item templates."""

import re

import entities
import pytest
from conftest import an_item
from conftest import log_in
from test_entities import open_the
from test_images import a_picture
from test_manage import choose
from test_manage import open_item

from dspace_tui.logo import change_logo
from dspace_tui.review import ReviewScreen
from dspace_tui.submission import SubmissionScreen


async def yes(here) -> None:
    """The questions about what is lost start on the other answer."""
    await here.press("up", "enter")


# Versions


@pytest.fixture
def versions(server, managed) -> list[dict]:
    """An item that is the first version of three, and someone who may do everything with it."""
    managed.may |= {"canCreateVersion", "canManageVersions"}
    managed.objects["core/items/item-draft"] = an_item(30) | {"uuid": "item-draft", "inArchive": False}
    for number in (23, 24):
        managed.objects[f"core/items/item-{number}"] = an_item(number)
    # DSpace takes the old ones out of the archive
    managed.objects["core/items/item-25"]["inArchive"] = False
    server.linking.versions = [
        {"version": 3, "item": "item-24", "summary": "New maps"},
        {"version": 2, "item": "item-23", "hidden": True},
        {"version": 1, "item": "item-25"},
    ]
    return server.linking.versions


async def test_an_item_with_one_version(server, terminal, managed):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "Versions" not in here.text
        await here.press("escape")
        managed.may = {"canCreateVersion"}
        await open_item(here)
        await choose(here, "Versions")
        assert "This item has only one version. Press a to start a new one." in here.text


async def test_readers_go_from_a_version_to_another(server, terminal, versions):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "1. There is a newer one, 3" in here.text
        await here.press("v")
        assert "2026-02-03 · the newest · New maps" in here.text
        assert "not in the repository yet" not in here.text
        assert "New version" not in here.text
        await here.point("#form", "Version 2")
        assert "You can't see it." in here.text
        await here.press("enter")
        await here.point("#form", "Version 3")
        await here.press("enter")
        assert "Item number 24" in here.text and "3, the newest" in here.text


async def test_starts_a_version(server, terminal, versions, managed):
    versions.clear()
    managed.objects["core/items/item-25"]["inArchive"] = True
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Versions")
        await here.press("a")
        assert "It starts as a copy of this item" in here.text
        await here.type("With new tables")
        await here.press("enter")
        assert isinstance(here.app.screen, SubmissionScreen)
        await here.press("escape")
        assert "not in the repository yet · With new tables" in here.text
        assert "delete it in My DSpace" in here.text
        # The server only takes one at a time
        assert "New version" not in here.text
        await here.press("enter")
        assert "Delete it" not in here.text
        await here.press("enter")
        assert isinstance(here.app.screen, SubmissionScreen)
        await here.press("escape")
        # Now it is in the review
        server.linking.draft = server.depositing.with_errors(server.depositing.add(101, "workflowitem"))
        await here.press("enter", "enter")
        assert isinstance(here.app.screen, ReviewScreen)
        await here.press("escape")
        server.linking.draft = None
        await here.press("enter", "enter")
        assert here.notices[-1] == "It is not waiting any more."


async def test_says_what_is_different_in_a_version(server, terminal, versions):
    async with terminal(server.url) as here:
        await open_item(here)
        await here.press("v")
        await here.point("#form", "Version 3")
        await here.press("enter")
        await here.point("OptionList", "Say what is different")
        await here.press("enter", "ctrl+u")
        await here.type("Better maps")
        await here.press("enter")
        assert versions[0]["summary"] == "Better maps"
        assert "Better maps" in here.text


async def test_deletes_a_version(server, terminal, versions, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        await here.press("v")
        await here.point("#form", "Version 3")
        await here.press("delete", "escape")
        assert "core/items/item-24" in managed.objects
        await here.press("delete")
        await yes(here)
        assert here.notices == ["Version 3 was deleted"]
        assert "core/items/item-24" not in managed.objects
        # Then the page of the one that is gone closes too
        versions.pop(0)
        await here.press("r")
        await here.point("#form", "Version 1")
        await here.press("enter")
        await here.point("OptionList", "Delete it")
        await here.press("enter")
        await yes(here)
        assert "Recent submissions" in here.text


# Relationships


@pytest.fixture
def people(server, managed):
    """A book with two authors, and someone who may relate it to others."""
    entities.add_to(server)
    managed.may = {"canManageRelationships"}
    linking = server.linking
    linking.has_kinds = True
    linking.relate(0, entities.BOOK, entities.RAFA)
    linking.relate(0, entities.BOOK, entities.MAJA)
    return linking


async def open_the_book(here) -> None:
    await log_in(here)
    await open_the(here, "Ice and people")
    await choose(here, "Related items")


async def test_sorts_and_removes_what_is_related(server, terminal, people):
    async with terminal(server.url) as here:
        await open_the_book(here)
        rows = here.app.screen.query_one("#form")
        assert [row.label for row in rows.rows] == ["Authors", "Costa, Rafael", "Lind, Maja"]
        await here.press("K", "J", "J")
        assert [one["leftPlace"] for one in people.relationships] == [1, 0]
        assert [row.label for row in rows.rows] == ["Authors", "Lind, Maja", "Costa, Rafael"]
        await here.press("delete", "escape")
        assert not people.removed
        await here.press("delete", "enter")
        assert people.removed == [(1, "left")]
        await here.press("delete", "down", "enter")
        assert people.removed[1:] == [(2, "none")]
        assert "Nothing is related to this item yet." in here.text


async def test_relates_an_item_to_another(server, terminal, people):
    people.relationships.pop()
    async with terminal(server.url) as here:
        await open_the_book(here)
        await here.press("a")
        assert "Authors" in here.text and "Editors" in here.text
        assert "(person)" not in here.text
        await here.press("enter")
        # Only people, without the one that is there already
        window = here.app.screen.query_one("OptionList")
        assert window.option_count == 1
        await here.press("enter", "enter")
        assert [(one["left"], one["right"]) for one in people.relationships] == [
            (entities.BOOK, entities.RAFA),
            (entities.BOOK, entities.MAJA),
        ]
        await here.point("#form", "Lind, Maja")
        await here.press("enter")
        assert "Glaciologist" in here.text


async def test_relates_from_the_other_side(server, terminal, people):
    async with terminal(server.url) as here:
        await log_in(here)
        await open_the(here, "Lind, Maja")
        await choose(here, "Related items")
        assert "Publications as author" in here.text and "Ice and people" in here.text
        await here.press("a")
        await here.point("OptionList", "Publications as author")
        await here.press("enter")
        here.app.screen.query_one("Input").value = "Report 12"
        await here.pilot.pause(0.4)
        await here.settle()
        await here.point("OptionList", "Report 12")
        await here.press("enter")
        assert people.relationships[-1]["right"] == entities.MAJA
        await here.press("delete", "enter")
        assert people.removed[-1][1] == "right"


async def test_someone_related_them_first(server, terminal, people):
    found = people.relationships.pop()
    async with terminal(server.url) as here:
        await open_the_book(here)
        await here.press("a", "enter")
        people.relationships.append(found)
        await here.press("enter", "enter")
        assert here.notices == ["They are related already."]
        assert len(people.relationships) == 2


@pytest.mark.parametrize(
    ("option", "kept"), [("Keep it in them", ["0", "1"]), ("Take it out of them", []), ("Choose for each", ["0", "1"])]
)
async def test_the_related_items_can_keep_what_they_show(server, terminal, people, managed, option, kept):
    managed.may.add("canDelete")
    managed.put(f"core/items/{entities.BOOK}", next(one for one in server.items if one["uuid"] == entities.BOOK))
    people.relate(1, entities.BOOK, entities.MAJA)
    async with terminal(server.url) as here:
        await log_in(here)
        await open_the(here, "Ice and people")
        await choose(here, "Delete it")
        await here.point("OptionList", option)
        await here.press("enter")
        if "Choose" in option:
            await here.press("ctrl+s")
        await here.press("up", "enter")
        assert "The item was deleted" in here.notices
    [sent] = [path for path in server.requests if "copyVirtualMetadata" in path] or [""]
    assert re.findall(r"copyVirtualMetadata=(\w+)", sent) == kept


async def test_items_without_a_kind_have_no_relationships(server, terminal, managed):
    managed.may = {"canManageRelationships", "canEditMetadata"}
    async with terminal(server.url) as here:
        await open_item(here)
        await here.press("e")
        assert "Edit the metadata" in here.text and "Related items" not in here.text


# Other collections


async def test_shows_an_item_in_another_collection(server, terminal, managed):
    managed.may = {"canManageMappings"}
    mapped = managed.lists.setdefault("core/items/item-25/mappedCollections", [])
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Other collections")
        await here.press("a", "enter", "enter")
        assert [one["name"] for one in mapped] == ["Drafts"]
        await here.press("a")
        assert "Nothing here with this name." in here.text
        await here.press("escape")
        await here.point("#form", "Drafts")
        await here.press("delete")
        await yes(here)
        assert mapped == []


async def test_the_items_of_other_collections(server, terminal, managed):
    managed.may = {"canManageMappings"}
    here_too = managed.lists["core/collections/collection-1/mappedItems"] = [server.items[3]]
    managed.objects["core/items/item-4"] = server.items[3]
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3", "enter", "down")
        await here.pilot.pause(0.4)
        await here.settle()
        await choose(here, "Items of other collections")
        assert "Item number 04" in here.text
        await here.press("delete")
        await yes(here)
        assert ("DELETE", "core/items/item-4/mappedCollections/collection-1", "") in managed.changes
        here_too.clear()
        await here.press("r")
        assert "No items of other collections appear in this one." in here.text
        await here.press("a")
        here.app.screen.query_one("Input").value = "number 07"
        await here.pilot.pause(0.4)
        await here.settle()
        await here.press("enter", "enter")
        assert managed.changes[-1][1] == "core/items/item-7/mappedCollections"


# What new items start with


async def open_the_collection(here) -> None:
    await log_in(here)
    await here.press("3", "enter", "down")
    await here.pilot.pause(0.4)
    await here.settle()


async def test_what_new_items_start_with(server, terminal, managed):
    templates = server.linking.templates
    async with terminal(server.url) as here:
        await open_the_collection(here)
        await choose(here, "What new items start with")
        assert "New items start with nothing filled in." in here.text
        assert "Clear it all" not in here.text
        await here.press("a", "escape")
        assert templates == {}
        for text in ("Water", "Ice"):
            await here.press("a")
            await here.type(f"dc.subject\n{text}")
            if text == "Ice":
                here.app.screen.query_one("TextArea").text = text
            await here.press("ctrl+s")
        found = templates["collection-1"]["metadata"]["dc.subject"]
        assert [one["value"] for one in found] == ["Water", "Ice"]
        await here.press("delete")
        await yes(here)
        assert len(found) == 1
        await here.press("x")
        await yes(here)
        assert templates == {}
        assert "New items start with nothing filled in." in here.text


# Logos


@pytest.fixture
def logos(server, managed) -> dict[str, tuple[str, bytes]]:
    return server.linking.logos


async def test_gives_a_collection_a_logo(server, terminal, logos, tmp_path):
    pytest.importorskip("textual_image")
    (tmp_path / "logo.png").write_bytes(a_picture())
    (tmp_path / "words.txt").write_text("words")
    async with terminal(server.url) as here:
        await open_the_collection(here)
        picture = here.app.screen.query_one("#logo")
        assert not picture.display
        for name in ("words.txt", "logo.png"):
            await choose(here, "Logo")
            here.app.screen.query_one("Input").value = str(tmp_path / name)
            await here.press("enter")
        assert here.notices == ["words.txt is not a picture.", "It has a new logo"]
        assert logos["collections/collection-1"] == ("logo.png", a_picture())
        await here.pilot.pause(0.4)
        await here.settle()
        assert picture.display
        await here.press("up")
        assert not picture.display


async def test_changes_and_removes_a_logo(server, terminal, logos, tmp_path):
    logos["communities/community-1"] = "old.png", b"old"
    (tmp_path / "new.png").write_bytes(b"new")
    server.linking.refuses_logo = "new.png"
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3")
        await here.pilot.pause(0.4)
        await here.settle()
        for _ in range(2):
            await choose(here, "Logo")
            await here.press("enter")
            here.app.screen.query_one("Input").value = str(tmp_path / "new.png")
            await here.press("enter")
            if server.linking.refuses_logo:
                # The old one comes back
                assert logos["communities/community-1"] == ("old.png", b"old")
                server.linking.refuses_logo = ""
        assert logos["communities/community-1"] == ("new.png", b"new")
        await choose(here, "Logo")
        await here.press("down", "enter")
        await yes(here)
        assert logos == {}


async def test_a_logo_that_the_server_does_not_tell(server, terminal, logos, managed):
    async with terminal(server.url) as here:
        await log_in(here)
        obj = await here.app.client.get_community("community-1")
        server.linking.answer_logo = lambda *_: (500, {"status": 500, "message": "It broke"})
        await change_logo(here.app.screen, obj, lambda: None)
        await here.settle()
        assert "It broke" in here.notices[0]


# What readers don't find


async def test_the_items_that_readers_do_not_find(server, terminal, administered, managed):
    server.items[2]["withdrawn"] = True
    server.items[4]["discoverable"] = False
    for number in (3, 5):
        managed.objects[f"core/items/item-{number}"] = server.items[number - 1]
    managed.may |= {"reinstateItem"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("5")
        await here.point("#sections", "Withdrawn or hidden")
        assert "withdrawn" in here.text and "not in the searches" in here.text
        await here.press("f")
        await here.type("number 03")
        await here.pilot.pause(0.4)
        await here.settle()
        assert "1-1 of 1" in here.text and "Item number 05" not in here.text
        await here.press("enter", "enter", "e")
        assert "Put it back in the repository" in here.text
        await here.press("escape", "escape")
        await here.point("#records", "Item number 03")
        await here.press("delete")
        assert "The item and its files are gone" in here.text
        await yes(here)
        assert "core/items/item-3" not in managed.objects
