import csv
import json

import pytest
from conftest import an_item
from conftest import dso
from conftest import log_in
from managing import value

from dspace_tui.settings import Settings

FIRST, SECOND = "core/items/item-1", "core/items/item-2"


def texts(item: dict, field: str) -> list[str]:
    return [one["value"] for one in item["metadata"].get(field, [])]


@pytest.fixture
def twins(server, managed):
    """An item twice: the second one, in another collection, has more in it."""
    managed.schemas["dc"] += [("relation", "replaces"), ("relation", "isreplacedby")]
    first = an_item(1, dc_title=["On light"], dc_date_issued=["2019"], dc_subject=["Light"])
    second = an_item(
        2, dc_title=["ON LIGHT."], dc_date_issued=["2019-05"], dc_subject=["light", "Optics"], dc_language_iso=["en"]
    )
    second["metadata"]["dc.contributor.author"] = [value("Doe, J.")]
    server.items = [first, second, *(an_item(number) for number in range(3, 6))]
    for item in server.items:
        managed.put(f"core/items/{item['uuid']}", item)
        managed.lists[f"core/items/{item['uuid']}/mappedCollections"] = []
    managed.collection_of |= {"item-1": "collection-1", "item-2": "collection-2"}
    files = {
        "item-1": [("thesis", "thesis.pdf", "one", True)],
        "item-2": [
            ("copy", "copy.pdf", "one", True),
            ("data", "data.csv", "two", True),
            ("no", "secret.pdf", "3", False),
        ],
    }
    for item, some in files.items():
        bundle = dso("bundle", f"bundle-{item}", 0, {"dc.title": ["ORIGINAL"]})
        managed.put(f"core/bundles/bundle-{item}", bundle, f"core/items/{item}/bundles")
        for uuid, name, sum_, is_open in some:
            check = {"checkSumAlgorithm": "MD5", "value": sum_}
            file = dso("bitstream", uuid, 0, {"dc.title": [name]}, sizeBytes=4, checkSum=check)
            managed.put(f"core/bitstreams/{uuid}", file, f"core/bundles/bundle-{item}/bitstreams")
            server.replies[f"/server/api/core/bitstreams/{uuid}/content"] = (200, b"text")
            managed.allow(uuid, group="Anonymous" if is_open else "Administrator")
    return managed


@pytest.fixture
def repeated(server, terminal, twins):
    """Opens the groups of the items that may be the same."""

    async def opened(here) -> None:
        await log_in(here)
        await here.press("5")
        await here.point("#sections", "Metadata check-up")
        await here.press("enter", "enter")
        await here.point("#form", "Read the items")
        await here.press("enter")
        await here.point("#form", "Items that may be the same")
        await here.press("enter")

    return lambda: terminal(server.url, size=(150, 60)), opened


def names(managed, item: str) -> list[str]:
    return [file["name"] for file in managed.lists[f"core/bundles/bundle-{item}/bitstreams"]]


@pytest.fixture(params=["page", "withdrawn"])
def old_address(request, folder):
    """What the old address shows, as the person chose the last time."""
    settings = Settings.load()
    settings.old_address = request.param
    settings.save()
    return request.param


async def test_makes_one_of_two_and_two_again(twins, repeated, folder, old_address):
    start, opened = repeated
    first, second = twins.objects[FIRST], twins.objects[SECOND]
    before = json.loads(json.dumps([first, second]))
    async with start() as here:
        await opened(here)
        assert "The same title, author and year" in here.text
        await here.press("enter")
        # The one with the most comes first, with what the other doesn't have
        assert here.text.index("ON LIGHT.") < here.text.index("On light")
        assert "3 files, 1 closed" in here.text
        assert "Optics" in here.text
        await here.point("#results", "On light")
        assert "Nothing. The others have all that it has." not in here.text
        await here.press("e")
        assert "✓ dc.subject  Optics" in here.text
        assert "✓ dc.language.iso  en" in here.text
        # It has another date and another author already
        assert "○ dc.date.issued  2019-05" in here.text
        assert "○ dc.contributor.author  Doe, J." in here.text
        assert "✓ File  data.csv" in here.text
        assert "✕ File  secret.pdf" in here.text
        assert "copy.pdf" not in here.text
        assert "This one gets 2 values, 1 file and 1 more collection" in " ".join(here.text.split())

        # A closed file could be open in the other item
        await here.point("#results", "secret.pdf")
        await here.press("enter")
        assert "Not open to everyone" in here.notices[-1]

        await here.press("ctrl+s", "ctrl+s")
        assert ("Withdrawn, but not deleted" in here.text) == (old_address == "withdrawn")
        await here.press("enter")
        assert before == [first, second], "The question starts on Cancel"
        await here.press("ctrl+s", "tab")
        await here.type("It is there now")
        await here.press("ctrl+s", "up", "enter")
        assert "No more items that may be the same." in here.text
        assert SECOND in twins.objects
        if old_address == "page":
            assert (second["withdrawn"], second["discoverable"]) == (False, False)
            assert texts(second, "dc.identifier.uri") == texts(first, "dc.identifier.uri")
            assert texts(second, "dc.description") == ["It is there now"]
        else:
            assert (second["withdrawn"], second["discoverable"]) == (True, True)
            assert texts(second, "dc.identifier.uri") == texts(before[1], "dc.identifier.uri")
            assert not texts(second, "dc.description")
        assert texts(first, "dc.subject") == ["Light", "Optics"]
        assert texts(first, "dc.language.iso") == ["en"]
        assert texts(first, "dc.date.issued") == ["2019"]
        assert texts(first, "dc.relation.replaces") == texts(before[1], "dc.identifier.uri")
        assert texts(second, "dc.relation.isreplacedby") == texts(first, "dc.identifier.uri")
        assert names(twins, "item-1") == ["thesis.pdf", "data.csv"]
        assert [one["uuid"] for one in twins.lists[f"{FIRST}/mappedCollections"]] == ["collection-2"]

        await here.press("escape")
        await here.point("#form", "Joined On light")
        assert "File added: data.csv" in here.text
        await here.press("enter", "enter")
        assert [first, second] == before
        assert names(twins, "item-1") == ["thesis.pdf"]
        assert not twins.lists[f"{FIRST}/mappedCollections"]
        assert "Changes that you made" not in here.text
        assert "1 group with 2 items" in here.text
    assert not list((folder / "data" / "changes").glob("*"))


async def test_stops_at_the_first_problem(server, twins, repeated):
    start, opened = repeated
    # The server that has the file does not answer
    server.replies["/server/api/core/bitstreams/data/content"] = (500, {})
    async with start() as here:
        await opened(here)
        await here.press("enter")
        await here.point("#results", "On light")
        await here.press("e", "ctrl+s", "ctrl+s", "up", "enter")
        assert "It stopped here" in here.notices[-1]
        assert twins.objects[SECOND]["discoverable"]
        assert texts(twins.objects[FIRST], "dc.subject") == ["Light"]
        # It can be tried again
        server.replies["/server/api/core/bitstreams/data/content"] = (200, b"text")
        await here.press("ctrl+s", "ctrl+s", "up", "enter")
        assert not twins.objects[SECOND]["discoverable"]


async def test_brings_only_what_is_marked(twins, repeated):
    start, opened = repeated
    async with start() as here:
        await opened(here)
        await here.press("enter")
        await here.point("#results", "On light")
        await here.press("e")
        for name in ("dc.subject", "data.csv", "Also in the collection", "dc.language.iso"):
            await here.point("#results", name)
            await here.press("enter")
        assert "This one stays as it is" in here.text
        await here.press("ctrl+s", "ctrl+s", "up", "enter")
        assert texts(twins.objects[FIRST], "dc.subject") == ["Light"]
        assert names(twins, "item-1") == ["thesis.pdf"]
        assert not twins.objects[SECOND]["discoverable"]


async def test_an_item_that_already_says_where_the_other_is(twins, repeated):
    start, opened = repeated
    twins.objects[SECOND]["metadata"]["dc.relation.isreplacedby"] = [value("https://repository.example.org/1")]
    async with start() as here:
        await opened(here)
        # There is nothing to open in that line
        form = here.app.screen.query_one("#form")
        assert next(row.value for row in form.rows if row.label == "Items that may be the same") == "0"


async def test_only_the_address_of_the_handle_changes(twins, repeated):
    start, opened = repeated
    addresses = twins.objects[SECOND]["metadata"]["dc.identifier.uri"]
    addresses.insert(0, value("https://publisher.example.org/article"))
    async with start() as here:
        await opened(here)
        await here.press("enter")
        await here.point("#results", "On light")
        await here.press("e", "ctrl+s", "ctrl+s", "up", "enter")
        [ours] = texts(twins.objects[FIRST], "dc.identifier.uri")
        assert texts(twins.objects[SECOND], "dc.identifier.uri") == ["https://publisher.example.org/article", ours]


async def test_warns_when_only_the_copy_is_open(twins, repeated):
    start, opened = repeated
    next(one for one in twins.policies.values() if one["_resource"] == "thesis")["_group"] = "Administrator"
    async with start() as here:
        await opened(here)
        await here.press("enter")
        await here.point("#results", "On light")
        await here.press("e")
        assert "The one that stays has it too, but not open to everyone" in here.text


async def test_says_that_they_are_different(twins, repeated, folder):
    start, opened = repeated
    async with start() as here:
        await opened(here)
        await here.press("d")
        with open(here.notices[-1], encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        assert [(row["Group"], row["Title"], row["Item"]) for row in rows] == [
            ("1", "On light", "item-1"),
            ("1", "ON LIGHT.", "item-2"),
        ]
        await here.press("delete")
        assert "No more items that may be the same." in here.text
        await here.press("u")
        assert "2 items" in here.text
        await here.press("delete", "escape")
        assert "Items that may be the same" in here.text and "1 group with" not in here.text


async def test_opens_an_item_of_the_group(repeated):
    start, opened = repeated
    async with start() as here:
        await opened(here)
        await here.press("enter", "enter")
        assert "What item 2 is about." in here.text
