import pytest
from conftest import dso
from conftest import log_in


async def choose(here, option: str) -> None:
    await here.press("e")
    await here.point("OptionList", option)
    await here.press("enter")


def values(obj: dict, field: str) -> list[str]:
    return [value["value"] for value in obj["metadata"].get(field, [])]


@pytest.fixture
def item(managed) -> dict:
    return managed.objects["core/items/item-25"]


async def open_item(here) -> None:
    await log_in(here)
    await here.press("enter")


async def test_only_offers_what_the_server_allows(server, terminal, managed):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "Manage" not in here.text
        await here.press("escape")
        managed.may = {"canEditMetadata"}
        await open_item(here)
        assert "Manage" in here.text
        await here.press("e")
        assert "Edit the metadata" in here.text
        assert "Delete" not in here.text
        managed.may = set()
        await here.press("escape", "r")
        assert "Manage" not in here.text


# Metadata


async def test_adds_a_value(server, terminal, managed, item):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        await here.press("a")
        await here.type("subj")
        await here.settle()
        # The ones that have it in the middle too
        for name in ("dc.subject", "dc.subject.mesh", "local.subject"):
            assert name in here.text
        await here.press("enter", "enter")
        await here.type("Water\ten")
        await here.press("ctrl+s")
        assert "Water  [en]" in here.text
        assert "Language: en" in here.text
        assert item["metadata"]["dc.subject"][0]["language"] == "en"
        await here.press("escape")
        assert " Water " in here.text


async def test_a_field_that_does_not_exist(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        await here.press("a")
        await here.type("dc.nothing\nWater")
        await here.press("ctrl+s")
        assert "The repository has no field with this name." in here.text
        here.app.screen.query_one("#field").value = "dc.subject"
        here.app.screen.query_one("TextArea").text = " "
        await here.press("ctrl+s")
        assert "Write a value first." in here.text
        await here.press("escape")
        assert not managed.changes


async def test_edits_a_value(server, terminal, managed, item):
    item["metadata"]["dc.contributor.author"][0] |= {"authority": "jane-1", "confidence": 600}
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        await here.point("#form", "Doe, Jane")
        assert "Authority: jane-1" in here.text
        await here.press("enter", "tab")
        await here.type("pt")
        await here.press("ctrl+s")
        # The language says nothing of who it is
        author = item["metadata"]["dc.contributor.author"][0]
        assert (author["authority"], author["language"]) == ("jane-1", "pt")
        await here.press("enter")
        await here.type("t")
        await here.press("ctrl+s")
        author = item["metadata"]["dc.contributor.author"][0]
        assert (author["value"], author["authority"], author["language"]) == ("Doe, Janet", None, "pt")


async def test_does_not_overwrite_what_someone_else_wrote(server, terminal, managed, item):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        await here.point("#form", "Doe, Jane")
        await here.press("enter")
        await here.type("t")
        item["metadata"]["dc.contributor.author"].insert(0, dict(item["metadata"]["dc.title"][0]))
        await here.press("ctrl+s")
        assert "Someone else changed this" in here.text
        assert not managed.changes
        await here.press("escape", "up", "enter")
        await here.press("delete", "up", "enter")
        assert here.notices[-1] == "Someone else changed this field, so nothing was removed."
        assert not managed.changes
        assert "Item number 25" in here.text


async def test_removes_a_value(server, terminal, managed, item):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        await here.point("#form", "Thesis")
        await here.press("delete", "enter")
        assert values(item, "dc.type") == ["Thesis"]
        await here.press("delete", "up", "enter")
        assert "dc.type" not in item["metadata"]
        assert "Thesis" not in here.text


async def test_what_comes_from_a_related_item_stays(server, terminal, managed, item):
    item["metadata"]["dc.contributor.author"][0]["authority"] = "virtual::12"
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        await here.point("#form", "Doe, Jane")
        assert "It comes from a related item" in here.text
        await here.press("enter", "delete")
        assert "Remove this value" not in here.text
        assert "Language" not in here.text


async def test_who_sees_a_value(server, terminal, managed, item):
    settings = {"metadataSecurityDefault": [], "metadataCustomSecurity": {"local.subject": [0, 1]}}
    server.replies["/server/api/core/securitysettings/none"] = (200, settings)
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Edit the metadata")
        assert "Who sees it" not in here.text
        await here.press("a")
        here.app.screen.query_one("#field").value = "local.subject"
        here.app.screen.query_one("TextArea").text = "Only for us"
        await here.press("ctrl+s")
        [value] = item["metadata"]["local.subject"]
        assert (value["value"], value["securityLevel"]) == ("Only for us", 1)
        assert "Only for us  · restricted" in here.text
        await here.press("v")
        await here.point("OptionList", "Everyone")
        await here.press("enter")
        [value] = item["metadata"]["local.subject"]
        assert (value["value"], value["securityLevel"]) == ("Only for us", 0)
        assert "restricted" not in here.text
        await here.point("#form", "dc.title")
        assert "Who sees it" not in here.text


# Files


async def test_describes_and_sorts_files(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Files")
        assert "The files that people see" in here.text
        await here.press("J")
        files = managed.lists["core/bundles/ORIGINAL/bitstreams"]
        assert [file["name"] for file in files] == ["data.csv", "thesis.pdf"]
        # The cursor went with it, and there is nothing below it
        await here.press("J", "enter")
        assert len(managed.changes) == 1
        await here.point("OptionList", "Name and description")
        await here.press("enter", "enter")
        await here.type("The whole text")
        await here.press("ctrl+s")
        assert values(files[1], "dc.description") == ["The whole text"]
        assert values(files[1], "dc.title") == ["thesis.pdf"]
        for option, primary in (("Open it first", {"ORIGINAL": "file-1"}), ("Don't open it first", {})):
            await here.press("enter")
            await here.point("OptionList", option)
            await here.press("enter")
            assert managed.primary == primary
            assert ("opens first" in here.text) == bool(primary)
        await here.press("escape")
        assert "The whole text" in here.text


async def test_all_that_can_be_done_with_a_file(server, terminal, managed, folder):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Files")
        await here.press("enter", "enter")
        assert (folder / "thesis.pdf").exists()
        await here.press("enter")
        await here.point("OptionList", "All its metadata")
        await here.press("enter")
        assert "Metadata: thesis.pdf" in here.text
        await here.press("escape", "enter")
        await here.point("OptionList", "Who can open it")
        await here.press("enter")
        assert "This file" in here.text
        assert "READ · from 2030-01-31" in here.text
        await here.press("escape", "enter")
        await here.point("OptionList", "Delete it")
        await here.press("enter", "enter")
        assert len(managed.lists["core/bundles/ORIGINAL/bitstreams"]) == 2
        managed.may = {"canManageBitstreamBundles"}
        await here.press("enter")
        assert "Download it" in here.text
        assert "Delete it" not in here.text


@pytest.mark.parametrize(("option", "name"), [("map.txt", "map.txt"), ("as it is now", "thesis.pdf")])
async def test_puts_a_file_in_the_place_of_another(server, terminal, managed, tmp_path, option, name):
    (tmp_path / "map.txt").write_text("a map")
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Files")
        await here.press("enter")
        # Not every server lets people do it
        assert "Put a new file" not in here.text
        managed.may.add("canReplaceBitstreamAdmin")
        await here.press("escape", "enter")
        await here.point("OptionList", "Put a new file in its place")
        await here.press("enter")
        here.app.screen.query_one("Input").value = str(tmp_path / "map.txt")
        await here.press("enter")
        await here.point("OptionList", option)
        await here.press("enter")
        assert here.notices == ["map.txt"]
        files = managed.lists["core/bundles/ORIGINAL/bitstreams"]
        assert [file["name"] for file in files] == [name, "data.csv"]
        assert "core/bitstreams/file-1" not in managed.objects


async def test_uploads_to_an_item_without_files(server, terminal, managed, tmp_path):
    (tmp_path / "map.txt").write_text("a map")
    managed.lists["core/items/item-25/bundles"].clear()
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Files")
        assert "This item has no files" in here.text
        await here.press("u")
        here.app.screen.query_one("Input").value = str(tmp_path / "map.txt")
        await here.press("enter")
        assert here.notices == ["map.txt"]
        assert "ORIGINAL" in here.text
        await here.press("delete", "up", "enter")
        assert "This item has no files" in here.text
        server.broken.add("/server/api/core/items/item-25/bundles")
        managed.lists["core/items/item-25/bundles"].clear()
        await here.press("u")
        here.app.screen.query_one("Input").value = str(tmp_path / "map.txt")
        await here.press("enter")
        assert here.notices[-1] == "The server answered 500: It broke"


@pytest.mark.parametrize("fails", [False, True])
async def test_an_upload_goes_on_after_leaving(server, terminal, managed, tmp_path, fails):
    (tmp_path / "map.txt").write_text("a map")
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Files")
        bundle = managed.lists["core/items/item-25/bundles"][0]["uuid"]
        path = f"core/bundles/{bundle}/bitstreams"
        before = len(managed.lists[path])
        if fails:
            server.broken.add(f"/server/api/{path}")
        server.ready.clear()
        await here.press("u")
        here.app.screen.query_one("Input").value = str(tmp_path / "map.txt")
        await here.pilot.press("enter")
        await here.pilot.pause(0.2)
        await here.press("escape")
        server.ready.set()
        while here.app.changes:
            await here.pilot.pause(0.01)
        assert len(managed.lists[path]) == before + (not fails)
        # Nobody is on the screen that would say it
        assert here.notices == (["The server answered 500: It broke"] if fails else [])


# Permissions


async def test_changes_a_permission(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Permissions")
        for text in ("This item", "Group of files ORIGINAL", "ORIGINAL / thesis.pdf", "Only administrators"):
            assert text in here.text
        await here.point("#form", "from 2030-01-31")
        await here.press("enter", "tab", "ctrl+u")
        await here.type("soon")
        await here.press("ctrl+s")
        assert "Write the days as 2030-01-31" in here.text
        await here.press("ctrl+u")
        await here.type("2031-01-31\t2030-01-31")
        await here.press("ctrl+s")
        assert "It would end before it starts." in here.text
        assert not managed.changes
        await here.press("ctrl+u", "shift+tab", "ctrl+u", "ctrl+s")
        assert managed.changes[-1][2] == [{"op": "remove", "path": "/startDate"}]
        assert "from 2030-01-31" not in here.text


async def test_gives_and_takes_a_permission(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Permissions")
        await here.point("#form", "Only administrators")
        await here.press("a")
        assert "New permission: Group of files ORIGINAL" in here.text
        await here.press("down", "enter")
        assert "rita@example.org" in here.text
        await here.type("rita")
        await here.pilot.pause(0.4)
        await here.settle()
        assert "Jane Doe" not in here.app.screen.query_one("OptionList").get_option_at_index(0).prompt
        await here.press("enter", "enter", "tab", "tab")
        await here.type("2040-01-31")
        await here.press("ctrl+s")
        policy = managed.policies[3]
        assert (policy["_resource"], policy["_person"], policy["_group"]) == ("ORIGINAL", "Rita Reader", "")
        assert (policy["action"], policy["endDate"], policy["policyType"]) == ("READ", "2040-01-31", "TYPE_CUSTOM")
        await here.point("#form", "Rita Reader")
        await here.press("delete", "up", "enter")
        assert 3 not in managed.policies


async def test_permissions_of_a_collection(server, terminal, managed):
    managed.allow("collection-1", group="Anonymous", action="DEFAULT_ITEM_READ", policyType=None)
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3", "space", "down")
        await choose(here, "Permissions")
        assert "See the items that are added to it" in here.text
        managed.objects.clear()
        server.broken.add("/server/api/authz/resourcepolicies/3")
        await here.press("delete", "up", "enter")
        assert here.notices == ["The server answered 500: It broke"]
        assert "DEFAULT_ITEM_READ" in here.text


# The item itself


async def test_hides_and_withdraws(server, terminal, managed, item):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Hide it")
        assert "Not in the searches" in here.text
        await here.press("e")
        assert "Show it in the searches" in here.text
        assert "Hide it" not in here.text
        await here.press("escape")
        await choose(here, "Withdraw it")
        await here.press("enter")
        assert not item["withdrawn"]
        await choose(here, "Withdraw it")
        await here.press("up", "enter")
        assert item["withdrawn"]
        managed.may = {"reinstateItem", "canMakeDiscoverable"}
        await here.press("r")
        assert "Withdrawn" in here.text
        await choose(here, "Put it back")
        await choose(here, "Show it")
        assert (item["withdrawn"], item["discoverable"]) == (False, True)


async def test_moves_an_item(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        await choose(here, "Move it")
        # Not the one where it already is
        assert "Physics" not in str(here.app.screen.query_one("OptionList").get_option_at_index(0).prompt)
        await here.press("enter", "enter")
        assert "Take the permissions" in here.text
        await here.press("down", "enter")
        assert managed.collection_of["item-25"] == "collection-2"
        assert "inheritPolicies=true" in next(path for path in server.requests if "inheritPolicies" in path)
        assert "Drafts" in here.text


async def test_deletes_an_item(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        server.broken.add("/server/api/core/items/item-25")
        await choose(here, "Delete it")
        await here.press("up", "enter")
        assert here.notices == ["The server answered 500: It broke"]
        assert "Files" in here.text
        server.broken.clear()
        await choose(here, "Delete it")
        await here.press("up", "enter")
        # The list behind it loads again
        assert "Recent submissions" in here.text
        assert len([path for path in server.requests if "sort=dc.date.accessioned" in path]) > 2


async def test_a_login_that_runs_out(server, terminal, managed):
    async with terminal(server.url) as here:
        await open_item(here)
        server.tokens.clear()
        await choose(here, "Hide it")
        assert "Your login ran out, so this was not done." in here.notices
        assert "Manage" not in here.text


# Communities and collections


async def test_creates_communities_and_collections(server, terminal, managed):
    managed.kinds = ["none", "Person"]
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3")
        await choose(here, "New community at the top")
        await here.press("ctrl+s")
        assert "It needs a name." in here.text
        await here.type("Maps\nOf the rivers")
        await here.press("ctrl+s")
        assert "Of the rivers" in here.text
        await choose(here, "New collection in it")
        await here.type("Old")
        here.app.screen.query_one("Select").value = "Person"
        await here.press("ctrl+s")
        assert "▪ Old" in here.text
        created = managed.changes[-1][2]["metadata"]
        assert {name: found[0]["value"] for name, found in created.items()} == {
            "dc.title": "Old",
            "dspace.entity.type": "Person",
        }
        await here.press("up")
        await choose(here, "New community in it")
        await here.type("Older")
        await here.press("escape")
        assert "What you wrote here is not saved." in here.text
        await here.press("enter", "ctrl+s")
        assert "Older" in here.text


async def test_edits_a_collection(server, terminal, managed):
    collection = managed.objects["core/collections/collection-1"]
    collection["metadata"] |= {
        "dc.description": dso("", "", 0, {"dc.title": ["<p>Old</p>", "<p>Velho</p>"]})["metadata"]["dc.title"],
        "dc.rights": dso("", "", 0, {"dc.title": ["All"]})["metadata"]["dc.title"],
    }
    collection["metadata"]["dc.description"][0]["language"] = "en"
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3", "space", "down")
        await choose(here, "Edit it")
        areas = {area.metadata: area for area in here.app.screen.query("TextArea")}
        areas["dc.description"].text = "<p>New</p>"
        areas["dc.rights"].text = ""
        here.app.screen.query("Input")[1].value = "About it"
        await here.press("ctrl+s")
        assert sorted((change["op"], change["path"]) for change in managed.changes[-1][2]) == [
            ("add", "/metadata/dc.description.abstract/-"),
            ("remove", "/metadata/dc.rights/0"),
            ("replace", "/metadata/dc.description/0"),
        ]
        assert values(collection, "dc.description") == ["<p>New</p>", "<p>Velho</p>"]
        assert collection["metadata"]["dc.description"][0]["language"] == "en"
        assert "About it" in here.text

        await choose(here, "Edit it")
        await here.type("!")
        collection["metadata"]["dc.title"][0]["value"] = "Changed"
        await here.press("ctrl+s")
        assert "Someone else changed this" in here.text
        await here.press("escape", "up", "enter")
        await choose(here, "All its metadata")
        await here.press("r", "escape")
        assert "▪ Changed" in here.text


async def test_deletes_a_collection(server, terminal, managed):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3", "space", "down")
        await choose(here, "Delete it")
        assert "It has 2 items." in here.text
        await here.press("enter")
        assert "Type delete, or press escape" in here.text
        await here.type("Delete\n")
        await here.settle()
        assert "core/collections/collection-1" not in managed.objects
        assert "Physics" not in here.text
        # The rest of the tree stays open
        assert "▪ Drafts" in here.text


async def test_the_tree_stays_open_when_it_loads_again(server, terminal, managed):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3", "space", "down", "down", "r")
        assert "▪ Drafts" in here.text
        assert here.app.screen.current.name == "Drafts"


async def test_who_may_not_manage(server, terminal, managed):
    managed.may, server.may = set(), {"canSubmit"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3", "e")
        assert "Manage" not in here.text
        assert "New community" not in here.text
