"""Changes to fields with values in several languages, in a real server. Since DSpace 10 it hides some of them."""

import os

import pytest
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation

from dspace_tui.changes import Change
from dspace_tui.changes import History
from dspace_tui.changes import add_again
from dspace_tui.changes import apply
from dspace_tui.changes import undo
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import open_client
from dspace_tui.joining import Step
from dspace_tui.joining import do_step
from dspace_tui.joining import parts_of
from dspace_tui.joining import read_whole
from dspace_tui.joining import steps_of
from dspace_tui.joining import undo_step
from dspace_tui.manage import fetch
from dspace_tui.manage import patches_of
from dspace_tui.manage import update
from dspace_tui.manage import values_in
from dspace_tui.metadata import MetadataScreen
from dspace_tui.people import save_group

pytestmark = [pytest.mark.server, pytest.mark.xdist_group("server")]
SERVER = os.environ.get("DSPACE_SERVER", "http://localhost:8080/server")
FIELD = "dc.description"
# The language of the server is English, so DSpace 10 answers with only the second one
VALUES = [("Sobre a luz", "pt_BR"), ("About light", "en"), ("Sur la lumière", "fr"), ("No language", None)]


def texts(obj) -> list[tuple[str, str | None]]:
    return [(value.value, value.language) for value in values_in(obj, FIELD)]


def with_values(field: str = FIELD) -> list[MetadataPatch]:
    values = [Metadata(value=text, language=language) for text, language in VALUES]
    return [MetadataPatch(op=PatchOperation.ADD, path=f"/metadata/{field}/-", value=value) for value in values]


@pytest.fixture
async def client():
    async with await open_client(SERVER) as found:
        await found.login("admin@example.org", "admin")
        yield found


@pytest.fixture
async def things(client):
    """One of each thing that has metadata, with the same description in several languages."""
    community = await client.create_community({"dc.title": "Languages"})
    group = await client.create_eperson_group("Languages")
    try:
        collection = await client.create_collection({"dc.title": "Languages"}, community)
        item = await client.create_item({"dc.title": "Light"}, collection)
        file = await client.upload_bitstream(await client.create_bundle(item), b"words", name="light.txt")
        found = {
            "community": community,
            "collection": collection,
            "item": item,
            "bitstream": file,
            "itemtemplate": await client.create_item_template(collection),
        }
        found = {kind: await update(client, obj, with_values()) for kind, obj in found.items()}
        await client.update_eperson_group_metadata(group, with_values())
        yield {**found, "group": await client.get_group(group)}
    finally:
        await client.delete_community(community)
        await client.delete_eperson_group(group)


async def test_sees_every_language(client, things):
    for obj in things.values():
        assert texts(obj) == VALUES
    found = await client.search("Light", dso_type="item", scope=things["community"])
    for hit in found.hits:
        assert texts(hit.object) == VALUES
    page = await client.get_items(size=1)
    async for item in client.iterate(page):
        if item.uuid == things["item"].uuid:
            assert texts(item) == VALUES


async def test_changes_one_language(client, things, terminal):
    for kind in ("community", "collection", "item", "bitstream", "itemtemplate"):
        patch = MetadataPatch(op=PatchOperation.REPLACE, path=f"/metadata/{FIELD}/1", value=Metadata(value="New"))
        await update(client, things[kind], [patch])
        await update(client, things[kind], [MetadataPatch(op=PatchOperation.REMOVE, path=f"/metadata/{FIELD}/2")])
        assert texts(await fetch(client, things[kind])) == [VALUES[0], ("New", None), VALUES[3]], kind
    for kind in ("community", "collection", "bitstream"):
        obj = await fetch(client, things[kind])
        await update(client, obj, patches_of(obj, {FIELD: "Outra"}))
        assert texts(await fetch(client, obj)) == [("Outra", "pt_BR"), ("New", None), VALUES[3]], kind
    group = things["group"]
    group = await save_group(client, group, {"name": "Languages", "description": "Outra"})
    assert texts(await client.get_group(group)) == [("Outra", "pt_BR"), *VALUES[1:]]


async def test_changes_it_on_the_screen(client, things, terminal):
    async with terminal(SERVER) as here:
        await here.app.log_in(lambda new: new.login("admin@example.org", "admin"))
        await here.settle()
        await here.app.push_screen(MetadataScreen(things["item"], "home"))
        await here.settle()
        await here.point("#form", "About light")
        await here.press("enter")
        await here.type(" and shadow")
        await here.press("ctrl+s")
        changed = [VALUES[0], ("About light and shadow", "en"), *VALUES[2:]]
        assert texts(await fetch(client, things["item"])) == changed
        await here.point("#form", "Sur la lumière")
        await here.press("delete", "up", "enter")
        assert texts(await fetch(client, things["item"])) == [*changed[:2], changed[3]]


async def test_corrects_and_undoes_many(client, things):
    item = things["item"]
    values = values_in(item, FIELD)
    history = History.start(SERVER, "Test")
    await apply(client, history, item.uuid, [Change(FIELD, 1, values[1], None), Change(FIELD, 2, values[2], "Lumière")])
    assert texts(await fetch(client, item)) == [VALUES[0], ("Lumière", "fr"), VALUES[3]]
    await undo(client, history, history.edits[item.uuid])
    assert texts(await fetch(client, item)) == VALUES


async def test_does_not_undo_what_was_done_without_seeing_all(client, things):
    """As the versions before this one wrote it down."""
    item = things["item"]
    history = History.start(SERVER, "Test")
    [seen] = [value for value in values_in(item, FIELD) if value.language == "en"]
    await apply(client, history, item.uuid, [Change(FIELD, 1, seen, "Light")])
    edit = history.edits[item.uuid]
    edit.after = {FIELD: ["Light"]}
    with pytest.raises(ServerProblem, match="Someone changed it"):
        await undo(client, history, edit)
    assert texts(await fetch(client, item)) == [VALUES[0], ("Light", "en"), *VALUES[2:]]


async def test_joins_and_undoes(client, things):
    item = things["item"]
    history = History.start(SERVER, "Test")
    more = [{"field": FIELD, "value": {"value": "Licht", "language": "de"}}]
    await do_step(client, history, Step("values", "Light", item.uuid, {"values": more}))
    assert texts(await fetch(client, item)) == [*VALUES, ("Licht", "de")]
    await undo_step(client, history, 1)
    assert texts(await fetch(client, item)) == VALUES


# Who can see each value. Only DSpace 10 has it


@pytest.fixture
async def restricted(client, things):
    """An item with values that only some people see, by their numbers."""
    if not client.knows_all:
        pytest.skip("Everyone sees all the values")
    item = await client.create_item({"dc.title": "Restricted"}, things["collection"])
    values = [("For the group", 1), ("For administrators", 2), ("For everyone", None)]
    patches = [add_again(FIELD, Metadata(value=text), level) for text, level in values]
    await client.update_item_metadata(item, patches)
    assert await levels(client, item) == values
    return item


async def levels(client, item, kind: str = "items") -> list[tuple[str, int | None]]:
    found = (await client._request("GET", f"api/core/{kind}/{item.uuid}")).json()["metadata"].get(FIELD, [])
    return [(value["value"], value.get("securityLevel")) for value in found]


async def test_a_change_keeps_who_sees_a_value(client, restricted, terminal):
    async with terminal(SERVER) as here:
        await here.app.log_in(lambda new: new.login("admin@example.org", "admin"))
        await here.settle()
        await here.app.push_screen(MetadataScreen(restricted, "home"))
        await here.settle()
        await here.point("#form", "For the group")
        await here.press("enter")
        await here.type(" of readers")
        await here.press("ctrl+s")
        assert "For the group of readers" in here.text
    remove = MetadataPatch(op=PatchOperation.REMOVE, path=f"/metadata/{FIELD}/0")
    # The second one is the first by now
    new = MetadataPatch(op=PatchOperation.REPLACE, path=f"/metadata/{FIELD}/0", value=Metadata(value="New"))
    assert (await levels(client, restricted))[0] == ("For the group of readers", 1)
    await client.update_item_metadata(restricted, [remove, new])
    assert await levels(client, restricted) == [("New", 2), ("For everyone", None)]


async def test_the_other_things_keep_who_sees_a_value(client, things, restricted):
    for kind in ("itemtemplate", "collection", "bitstream"):
        await update(client, things[kind], [add_again(FIELD, Metadata(value="For the group"), 1)])
        new = MetadataPatch(op=PatchOperation.REPLACE, path=f"/metadata/{FIELD}/4", value=Metadata(value="New"))
        move = MetadataPatch(op=PatchOperation.MOVE, path=f"/metadata/{FIELD}/0", from_field=f"/metadata/{FIELD}/4")
        await update(client, things[kind], [new, move])
        assert (await levels(client, things[kind], f"{kind}s"))[:2] == [("New", 1), (VALUES[0][0], None)], kind


async def test_undoing_keeps_who_sees_a_value(client, restricted):
    before = await levels(client, restricted)
    values = values_in(await fetch(client, restricted), FIELD)
    history = History.start(SERVER, "Test")
    changes = [Change(FIELD, 0, values[0], "Group"), Change(FIELD, 1, values[1], None)]
    await apply(client, history, restricted.uuid, changes)
    assert await levels(client, restricted) == [("Group", 1), before[2]]
    history = History.load(history.path)
    await undo(client, history, history.edits[restricted.uuid])
    assert await levels(client, restricted) == before


async def test_joining_keeps_who_sees_a_value(client, things, restricted):
    keep = await client.create_item({"dc.title": "Kept"}, things["collection"])
    whole, other = await read_whole(client, keep.uuid), await read_whole(client, restricted.uuid)
    parts = [part for part in parts_of(whole, [other]) if part.label == FIELD]
    history = History.start(SERVER, "Test")
    for step in await steps_of(client, whole, [], parts):
        await do_step(client, history, step)
    assert await levels(client, keep) == await levels(client, restricted)


async def test_a_submission_keeps_who_sees_a_value(client, things, restricted):
    submission = await client.create_submission(things["collection"])
    item = await client.get_submission_item(submission)
    step = "traditionalpagetwo"
    values = [{"value": "For the group", "securityLevel": 1}, {"value": "For everyone"}]
    change = {"op": "add", "path": f"/sections/{step}/{FIELD}", "value": values}
    await client._request("PATCH", f"api/submission/workspaceitems/{submission.id}", json=[change])
    assert await levels(client, item) == [("For the group", 1), ("For everyone", None)]
    # As the form sends them, all at once
    new = [Metadata(value="Only the group"), Metadata(value="For everyone")]
    patch = MetadataPatch(op=PatchOperation.ADD, path=f"/sections/{step}/{FIELD}", value=new)
    await client.patch_submission(submission, [patch])
    assert await levels(client, item) == [("Only the group", 1), ("For everyone", None)]
