"""Checks on a disposable DSpace. The README says how to start it. Run with ``pytest -m server``."""

import base64
import os
import time

import pytest
from dspace import DSpaceClient
from dspace.content import CollectionAction
from dspace.dspace_objects import EndpointGroup

# In one process, because the tests share what is on the server
pytestmark = [pytest.mark.server, pytest.mark.xdist_group("server")]

# Black and white, two by two
PICTURE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAAAAABX3VL4AAAADElEQVR4nGNg+A+EAAYAAf+T0eSJAAAAAElFTkSuQmCC"
)

SERVER = os.environ.get("DSPACE_SERVER", "http://localhost:8080/server")


@pytest.fixture(scope="module", autouse=True)
def content():
    """Adds what the tests look for, and takes it out at the end."""
    with DSpaceClient(SERVER) as client:
        client.login("admin@example.org", "admin")
        community = client.create_community({"dc.title": "Test community", "dc.description.abstract": "For the tests"})
        collection = client.create_collection({"dc.title": "Test collection"}, community)
        for number in range(22):
            item = client.create_item(
                {
                    "dc.title": f"Zebrafish study {number:02}",
                    "dc.contributor.author": ["Zimmer, Zoe"] if number % 2 else ["Zimmer, Zoe", "Zabala, Zac"],
                    "dc.date.issued": str(2000 + number),
                    "dc.subject": "Zebras",
                },
                collection,
            )
        client.upload_bitstream(client.create_bundle(item), b"stripes", name="zebra.txt")
        client.upload_bitstream(client.create_bundle(item, "THUMBNAIL"), PICTURE, name="zebra.txt.png")
        reader = client.create_eperson("reader@example.org", "Rita", "Reader")
        client.change_password(reader, "Reader-password-1")
        yield
        client.delete_community(community)
        client.delete_eperson(reader)


async def test_recent_submissions(terminal):
    async with terminal(SERVER) as here:
        assert "Zebrafish study 21" in here.text
        assert "Zimmer, Zoe" in here.text
        assert "2020" in here.text
        await here.press("n")
        assert "21-" in here.text


async def test_searches_and_downloads(terminal, folder):
    async with terminal(SERVER) as here:
        await here.press("slash")
        await here.type("zebrafish")
        await here.press("enter")
        assert "1-20 of 22" in here.text
        filters = here.app.screen.query_one("#filters")
        filters.focus()
        filters.highlighted = next(
            index for index, chosen in enumerate(filters.messages) if "Zabala" in getattr(chosen, "label", "")
        )
        await here.press("enter")
        assert "1-11 of 11" in here.text
        await here.press("x", "s")
        assert "Sort by" in here.text
        await here.press("escape", "slash")
        await here.type(" 21")
        await here.press("enter", "enter")
        assert "zebra.txt" in here.text
        assert here.app.screen.query_one("#thumbnail").display
        assert "Test collection" in here.text
        await here.press("d")
        assert (folder / "zebra.txt").read_bytes() == b"stripes"


async def test_goes_down_the_tree(terminal):
    async with terminal(SERVER) as here:
        await here.press("3")
        tree = here.app.screen.query_one("#tree")
        tree.move_cursor(next(node for node in tree.root.children if node.data.name == "Test community"))
        await here.settle()
        assert "For the tests" in here.text
        await here.press("space", "down")
        assert "Test collection" in here.text
        assert "1-20 of 22" in here.text
        await here.press("f")
        assert "In: Test collection" in here.text
        assert "1-20 of 22" in here.text


async def log_in(here, user: str, password: str) -> None:
    await here.press("l")
    await here.type(user)
    await here.press("enter")
    await here.type(password)
    await here.press("enter")


async def test_an_administrator(terminal):
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        assert "● Test Admin" in here.text
        await here.press("l")
        assert "Administrator" in here.text
        assert "Administer the whole repository" in here.text
        await here.press("enter")
        assert "not logged in" in here.text


async def test_a_user_without_permissions(terminal):
    async with terminal(SERVER) as here:
        await log_in(here, "reader@example.org", "wrong")
        assert "did not accept the login" in here.text
        await here.type("Reader-password-1")
        await here.press("enter")
        assert "● Rita Reader" in here.text
        await here.press("l")
        assert "Administer" not in here.text
        await here.press("down", "enter")
        assert "not logged in" in here.text


@pytest.fixture
def deposits():
    """A collection with a review that has one step where the reviewer can edit."""
    with DSpaceClient(SERVER) as client:
        client.login("admin@example.org", "admin")
        community = client.create_community({"dc.title": "Deposits"})
        collection = client.create_collection({"dc.title": "Reviewed theses"}, community)
        users = []
        for name, role in (("Sue", EndpointGroup.SUBMITTERS), ("Ed", EndpointGroup.WORKFLOW_EDITOR)):
            user = client.create_eperson(f"{name.lower()}@example.org", name, "Test")
            users.append(user)
            client.change_password(user, "Reader-password-1")
            client.add_group_member(client.create_collection_role(collection, role), user)
        with DSpaceClient(SERVER) as submitter:
            submitter.login("sue@example.org", "Reader-password-1")
            # The server takes a moment to notice the new permission
            for _ in range(60):
                if submitter.find_authorized_collections(CollectionAction.SUBMIT).objects:
                    break
                time.sleep(0.5)
        yield
        client.delete_community(community)
        for user in users:
            client.delete_eperson(user)


async def fill_in(here, field: str, text: str) -> None:
    await here.point("#form", field)
    await here.press("enter")
    await here.type(text)
    await here.press("ctrl+s")


async def test_from_a_submission_to_the_repository(terminal, deposits, tmp_path):
    (tmp_path / "thesis.txt").write_text("words")
    async with terminal(SERVER) as here:
        await log_in(here, "sue@example.org", "Reader-password-1")
        await here.press("4", "a", "enter", "enter")
        assert "Reviewed theses" in here.text
        await fill_in(here, "Title", "Stripes in the dark")
        await fill_in(here, "Author", "Zimmer, Zoe\nZabala, Zac")
        await fill_in(here, "Date of Issue", "2026-05")
        await fill_in(here, "Identifiers", "ISSN: 1234-5678")
        await here.point("#form", "Type")
        await here.press("enter")
        await here.point("OptionList", "Thesis")
        await here.press("enter", "ctrl+s", "u")
        here.app.screen.query_one("Input").value = str(tmp_path / "thesis.txt")
        await here.press("enter")
        await here.point("#form", "Not granted")
        await here.press("enter", "up", "enter")
        for text in ("Stripes in the dark", "Zimmer, Zoe; Zabala, Zac", "ISSN: 1234-5678", "thesis.txt", "Ready."):
            assert text in here.text
        await here.press("ctrl+s", "enter")
        assert "In review" in here.text
        await here.press("l", "enter")

        # Once it comes back with a reason, and once it is approved
        for decision in ("Reject", "Approve"):
            await log_in(here, "ed@example.org", "Reader-password-1")
            await here.press("4")
            await here.point("#reviews", "Stripes")
            await here.press("enter", "enter")
            assert "thesis.txt" in here.text
            await here.point("#actions", decision)
            await here.press("enter")
            if decision == "Reject":
                await here.type("Too dark")
                await here.press("ctrl+s")
            else:
                await here.press("escape")
                await here.point("#actions", "Edit")
                await here.press("enter")
                await fill_in(here, "Title", ", revised")
                await here.press("escape")
                await here.point("#actions", "Approve")
                await here.press("enter", "enter")
            assert "Stripes" not in here.text
            await here.press("l", "enter")
            await log_in(here, "sue@example.org", "Reader-password-1")
            await here.press("4")
            if decision == "Reject":
                await here.press("enter")
                assert "Too dark" in here.text
                await here.press("ctrl+s", "enter", "l", "enter")
        assert "Stripes in the dark, revised" in here.text
        assert "In the repository" in here.text


async def go_to(here, name: str) -> None:
    """Put the cursor on a community or a collection of the tree."""
    tree = here.app.screen.query_one("#tree")
    tree.focus()
    tree.move_cursor(next(node for node in tree._tree_nodes.values() if node.data and node.data.name == name))
    await here.settle()


async def choose(here, option: str) -> None:
    await here.press("e")
    await here.point("OptionList", option)
    await here.press("enter")


async def test_manages_the_content(terminal, tmp_path):
    (tmp_path / "map.txt").write_text("a map")
    (tmp_path / "notes.txt").write_text("some notes")
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("3")
        await go_to(here, "Test community")
        await choose(here, "New community in it")
        await here.type("Rivers")
        await here.press("ctrl+s")
        for name in ("Maps", "Drafts"):
            await go_to(here, "Rivers")
            await choose(here, "New collection in it")
            await here.type(name)
            await here.press("ctrl+s")
        await go_to(here, "Drafts")
        await choose(here, "Edit it")
        await here.type(" of maps")
        await here.press("tab")
        await here.type("Not for everyone")
        await here.press("ctrl+s")
        assert "Drafts of maps" in here.text
        assert "Not for everyone" in here.text

        with DSpaceClient(SERVER) as client:
            client.login("admin@example.org", "admin")
            drafts = next(
                found for found in client.iterate(client.get_collections(size=100)) if found.name == "Drafts of maps"
            )
            item = client.create_item({"dc.title": "The Amazon", "dc.subject": ["Water", "Wood"]}, drafts)
            here.app.open_item(item)
            await here.settle()

            await choose(here, "Edit the metadata")
            await here.press("a")
            await here.type("dc.contributor.author\nZabala, Zac\tpt")
            await here.press("ctrl+s")
            assert "Zabala, Zac  [pt]" in here.text
            await here.point("#form", "Water")
            await here.press("enter")
            await here.type(" and fish")
            await here.press("ctrl+s")
            await here.point("#form", "Wood")
            await here.press("delete", "up", "enter")
            await here.press("escape")
            assert client.get_item(item).metadata.keys() >= {"dc.contributor.author", "dc.subject"}
            assert [value.value for value in client.get_item(item).metadata["dc.subject"]] == ["Water and fish"]

            await choose(here, "Files")
            for name in ("map.txt", "notes.txt"):
                await here.press("u")
                here.app.screen.query_one("Input").value = str(tmp_path / name)
                await here.press("enter")
            await here.point("#form", "notes.txt")
            await here.press("K")
            assert here.text.index("notes.txt") < here.text.index("map.txt")
            await here.press("enter")
            await here.point("OptionList", "Name and description")
            await here.press("enter", "tab")
            await here.type("From the trip")
            await here.press("ctrl+s", "enter")
            await here.point("OptionList", "Open it first")
            await here.press("enter")
            assert "From the trip · opens first" in here.text
            await here.point("#form", "map.txt")
            await here.press("delete", "up", "enter", "escape")
            [bundle] = client.get_item_bundles(item).objects
            assert [file.name for file in client.get_bundle_bitstreams(bundle).objects] == ["notes.txt"]

            # An embargo of the item
            await choose(here, "Permissions")
            await here.press("enter", "tab")
            await here.type("2090-01-31")
            await here.press("ctrl+s")
            assert "from 2090-01-31" in here.text
            await here.press("a", "down", "enter")
            await here.type("reader")
            await here.pilot.pause(0.4)
            await here.settle()
            await here.press("enter", "enter", "ctrl+s")
            assert "Rita Reader" in here.text
            await here.point("#form", "Rita Reader")
            await here.press("delete", "up", "enter")
            assert "Rita Reader" not in here.text
            [policy] = client.get_resource_policies(item).objects
            assert str(policy.startDate) == "2090-01-31"
            await here.press("escape")

            await choose(here, "Hide it")
            assert "Not in the searches" in here.text
            await choose(here, "Withdraw it")
            await here.press("up", "enter")
            assert "Withdrawn" in here.text
            assert client.get_item(item).withdrawn
            await choose(here, "Put it back")
            await choose(here, "Show it")
            assert "Withdrawn" not in here.text
            await choose(here, "Move it")
            await here.type("Maps")
            await here.pilot.pause(0.4)
            await here.settle()
            await here.press("enter", "enter", "enter")
            assert client.get_item_owning_collection(item).name == "Maps"
            await choose(here, "Delete it")
            await here.press("up", "enter")
            assert "The Amazon" not in here.text

        await go_to(here, "Rivers")
        await choose(here, "Delete it")
        assert "Rivers" in str(here.app.screen.query_one(".note").content)
        await here.type("delete\n")
        await here.settle()
        assert "Rivers" not in here.text
        assert "Test community" in here.text
