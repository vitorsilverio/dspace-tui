"""Checks on a disposable DSpace. The README says how to start it. Run with ``pytest -m server``."""

import base64
import json
import os
import time
from contextlib import suppress
from datetime import date
from datetime import timedelta

import pytest
from dspace import DSpaceApiError
from dspace import DSpaceClient
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from dspace import PolicyAction
from dspace import SearchFilter
from dspace.content import CollectionAction
from dspace.dspace_objects import EndpointGroup

from dspace_tui.details import NOTHING
from dspace_tui.files import FilesScreen
from dspace_tui.logo import change_logo
from dspace_tui.mapping import MappedItemsScreen
from dspace_tui.metadata import MetadataScreen
from dspace_tui.quality import EventsScreen
from dspace_tui.submission import SubmissionScreen
from dspace_tui.supervision import SupervisionScreen
from dspace_tui.template import TemplateScreen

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


async def test_items_with_a_wrong_date(terminal):
    with DSpaceClient(SERVER) as client:
        client.login("admin@example.org", "admin")
        community = client.create_community({"dc.title": "Wrong dates"})
        try:
            collection = client.create_collection({"dc.title": "Wrong dates"}, community)
            for issued in ("0025-02-27", "[1998]", "9999"):
                client.create_item({"dc.title": f"From {issued}", "dc.date.issued": issued}, collection)
            time.sleep(3)
            async with terminal(SERVER) as here:
                assert "Last 100 years" in here.text
                assert "2000-20" in here.text
                await here.press("w")
                assert all(f"From {issued}" in here.text for issued in ("0025-02-27", "[1998]", "9999"))
                assert "1-3 of 3" in here.text
        finally:
            client.delete_community(community)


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
        for names, role in ((("Sue",), EndpointGroup.SUBMITTERS), (("Ed", "Kim"), EndpointGroup.WORKFLOW_EDITOR)):
            group = client.create_collection_role(collection, role)
            for name in names:
                user = client.create_eperson(f"{name.lower()}@example.org", name, "Test")
                users.append(user)
                client.change_password(user, "Reader-password-1")
                client.add_group_member(group, user)
        with DSpaceClient(SERVER) as submitter:
            submitter.login("sue@example.org", "Reader-password-1")
            # The server takes a moment to notice the new permission
            for _ in range(60):
                if submitter.find_authorized_collections(CollectionAction.SUBMIT).objects:
                    break
                time.sleep(0.5)
        yield collection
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


@pytest.fixture
def waiting(deposits):
    """Three submissions in the review. Ed took the first one."""
    with DSpaceClient(SERVER) as client:
        client.login("sue@example.org", "Reader-password-1")
        sent = []
        for title in ("Slow stripes", "Slower stripes", "Lost stripes"):
            metadata = {"dc.title": title, "dc.contributor.author": "Zimmer, Zoe", "dc.date.issued": "2026"}
            submission = client.fill_submission(client.create_submission(deposits), {**metadata, "dc.type": "Thesis"})
            submission = client.upload_submission_file(submission, b"words", name="thesis.txt")
            sent.append(client.submit(client.accept_submission_license(submission)).id)
    with DSpaceClient(SERVER) as client:
        client.login("ed@example.org", "Reader-password-1")
        tasks = client.get_pool_tasks(client.get_current_user()).objects
        client.claim_task(next(task for task in tasks if client.get_task_workflow_item(task).id == sent[0]))
    return deposits


async def test_moves_what_waits_for_a_review(terminal, waiting, tmp_path):
    async with terminal(SERVER, size=(150, 50)) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Waiting submissions")
        assert "Less than a week" in here.text
        await here.press("3")
        await go_to(here, "Deposits")
        await here.press("enter")
        await go_to(here, "Reviewed theses")
        await choose(here, "What waits to enter it")
        for text in ("Slow stripes", "Slower stripes", "Lost stripes", "Edit: Ed Test", "Edit: nobody took it"):
            assert text in here.text
        assert "Sue Test" in here.text
        await here.point("#filters", "Less than a week")
        await here.press("enter")
        assert "1-3 of 3" in here.text

        # From one reviewer to another
        await here.point("#results", "Slow stripes")
        await choose(here, "Give to a reviewer")
        await choose_found(here, "Kim")
        assert "Edit: Kim Test" in here.text
        assert "Edit: Ed Test" not in here.text
        await choose(here, "Return to the other reviewers")
        assert "Edit: Kim Test" not in here.text

        await here.point("#results", "Slower stripes")
        await choose(here, "Send back to the submitter")
        await here.press("up", "enter")
        assert "Not sent" in here.text
        # One that is in the review, and one that is not
        await here.press("a")
        await here.point("#results", "Slow stripes")
        await here.press("space", "d")
        assert len((tmp_path / "waiting-submissions.csv").read_text().splitlines()) == 3
        await choose(here, "Delete")
        await here.press("up", "enter")
        assert "Slower stripes" not in here.text
        assert "Lost stripes" not in here.text
        assert "Slow stripes" in here.text


@pytest.fixture
def mistakes(admin):
    """A collection with an item where a lot is wrong, and another one that is fine."""
    community = admin.create_community({"dc.title": "Mistakes"})
    collection = admin.create_collection({"dc.title": "Old articles"}, community)
    wrong = {
        "dc.title": "On  &amp;  stripes",
        "dc.contributor.author": "ZÃ©, Ana",
        "dc.date.issued": "[2019]",
        "dc.subject": ["Zebras", "Stripes", "Zebras", "Light", "Zebras"],
        "dc.identifier.issn": "03785955",
        "dc.type": "Article",
    }
    fine = {"dc.title": "On dots", "dc.contributor.author": "Zimmer, Zoe", "dc.date.issued": "2020"}
    item = admin.create_item(wrong, collection)
    admin.create_item({**fine, "dc.subject": "Dots", "dc.type": "Article"}, collection)
    # The search takes a moment to have them
    for _ in range(60):
        if admin.search(dso_type="item", scope=collection).page.totalElements == 2:
            break
        time.sleep(0.5)
    yield item
    admin.delete_community(community)


async def test_corrects_the_metadata(terminal, admin, mistakes):
    def texts(field: str) -> list[str]:
        return [value.value for value in admin.get_item(mistakes).metadata[field]]

    before = {field: texts(field) for field in ("dc.title", "dc.contributor.author", "dc.date.issued", "dc.subject")}
    async with terminal(SERVER, size=(150, 60)) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Metadata check-up")
        await here.point("#records", "Mistakes")
        await here.press("enter")
        rows = {row.label: row.value for row in here.app.screen.query_one("#form").rows}
        assert (rows["A title"], rows["An abstract"], rows["A file"]) == ("0", "2", "2")
        assert rows["Dates out of the search"] == "1"
        await here.point("#form", "An abstract")
        await here.press("enter")
        assert "On dots" in here.text
        await here.press("escape")
        await here.point("#form", "Read the items")
        await here.press("enter")
        for name in ("Extra spaces", "Codes of HTML", "Broken accents", "Dates that are", "ISSNs", "Repeated values"):
            await here.point("#form", name)
            await here.press("enter", "a", "ctrl+s", "enter")
            assert "Nothing more to correct here." in here.text
            await here.press("escape")
        assert texts("dc.title") == ["On & stripes"]
        assert texts("dc.contributor.author") == ["Zé, Ana"]
        assert texts("dc.date.issued") == ["2019"]
        assert texts("dc.identifier.issn") == ["0378-5955"]
        assert texts("dc.subject") == ["Zebras", "Stripes", "Light"]

        # The last change is the first one of the list
        for name in ("Repeated values", "ISSNs", "Dates that are", "Broken accents", "Codes of HTML", "Extra spaces"):
            await here.point("#form", f"· {name}")
            await here.press("enter", "enter")
        assert {field: texts(field) for field in before} == before
        assert "Changes that you made" not in here.text


@pytest.fixture
def twins(admin):
    """A thesis that is in two collections, as two items."""
    community = admin.create_community({"dc.title": "Twins"})
    found = []
    for collection, title, subjects, files in (
        ("Theses", "On stripes", ["Zebras"], ["thesis"]),
        ("Old system", "ON STRIPES.", ["Zebras", "Horses"], ["thesis", "data"]),
    ):
        collection = admin.create_collection({"dc.title": collection}, community)
        about = {"dc.title": title, "dc.contributor.author": "Zimmer, Zoe", "dc.date.issued": "2020"}
        item = admin.create_item({**about, "dc.subject": subjects}, collection)
        bundle = admin.create_bundle(item, "ORIGINAL")
        for name in files:
            admin.upload_bitstream(bundle, f"The {name}".encode(), name=f"{name}.txt")
        found.append(item)
    for _ in range(60):
        if admin.search(dso_type="item", scope=community).page.totalElements == 2:
            break
        time.sleep(0.5)
    yield found
    admin.delete_community(community)


async def test_makes_one_of_two_items(terminal, admin, twins):
    def all_of(item) -> tuple:
        now = admin.get_item(item)
        fields = {
            name: [value.value for value in now.metadata[name]] for name in now.metadata if "provenance" not in name
        }
        files = [
            file.name
            for bundle in admin.get_item_bundles(item).objects
            for file in admin.get_bundle_bitstreams(bundle).objects
        ]
        return now.withdrawn, fields, files, [one.name for one in admin.get_item_mapped_collections(item).objects]

    stays, goes = twins
    before = [all_of(item) for item in twins]
    async with terminal(SERVER, size=(150, 60)) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Metadata check-up")
        await here.point("#records", "Twins")
        await here.press("enter")
        await here.point("#form", "Read the items")
        await here.press("enter")
        await here.point("#form", "Items that may be the same")
        await here.press("enter", "enter")
        await here.point("#results", "On stripes")
        await here.press("e", "ctrl+s", "up", "enter")
        assert "No more items that may be the same." in here.text
        withdrawn, fields, files, mapped = all_of(stays)
        assert not withdrawn
        assert (fields["dc.subject"], files, mapped) == (
            ["Zebras", "Horses"],
            ["thesis.txt", "data.txt"],
            ["Old system"],
        )
        assert fields["dc.relation.replaces"] == before[1][1]["dc.identifier.uri"]
        withdrawn, fields, files, _ = all_of(goes)
        assert withdrawn
        assert files == ["thesis.txt", "data.txt"]
        assert fields["dc.relation.isreplacedby"] == before[0][1]["dc.identifier.uri"]

        await here.press("escape")
        await here.point("#form", "Joined On stripes")
        await here.press("enter", "enter")
        assert [all_of(item) for item in twins] == before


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


async def find(here, text: str) -> None:
    """Look for something in a list of the administration, and open it."""
    await here.press("f")
    here.app.screen.query_one("#find").value = text
    await here.pilot.pause(0.5)
    await here.settle()
    await here.point("#records", text)


async def fill_boxes(here, **values) -> None:
    for name, new in values.items():
        here.app.screen.query_one(f"#{name}").value = new
    await here.press("ctrl+s")


@pytest.fixture
def clean():
    """Takes out what a test that failed left behind, before and after."""

    def take_out() -> None:
        with DSpaceClient(SERVER) as client:
            client.login("admin@example.org", "admin")
            for person in client.find_epeople("zuri@example.org").objects:
                client.delete_eperson(person)
            for group in client.find_eperson_groups("Zebra keepers").objects:
                client.delete_eperson_group(group)
            for schema in list(client.iterate(client.get_metadata_schemas(size=100))):
                if schema.prefix == "zebra":
                    client.delete_metadata_schema(schema)
            for one in list(client.iterate(client.get_bitstream_formats(size=100))):
                if one.shortDescription == "Zebra pattern":
                    client.delete_bitstream_format(one)

    take_out()
    yield
    take_out()


async def test_manages_people_and_registries(terminal, clean):
    async with terminal(SERVER) as here:
        with DSpaceClient(SERVER) as client:
            client.login("admin@example.org", "admin")
            await log_in(here, "admin@example.org", "admin")
            await here.press("5", "enter", "a")
            await fill_boxes(here, first="Zuri", last="Tester", email="zuri@example.org")
            assert "Person: Zuri Tester" in here.text
            await here.press("escape", "a")
            await fill_boxes(here, first="Other", last="Zuri", email="zuri@example.org")
            assert "already belongs to someone" in here.text
            await here.press("escape", "up", "enter")
            await find(here, "zuri@example.org")
            await here.press("enter")
            person = client.find_eperson_by_email("zuri@example.org")
            await here.press("enter")
            await fill_boxes(here, last="Zebra", login=False)
            assert "Person: Zuri Zebra" in here.text
            assert not client.get_eperson(person).canLogIn
            await here.press("escape")

            await here.point("#sections", "Groups")
            await here.press("enter", "a")
            await fill_boxes(here, name="Zebra keepers", description="For the tests")
            await here.press("a", "enter")
            await here.type("zuri")
            await here.pilot.pause(0.5)
            await here.settle()
            await here.press("enter", "enter")
            assert "zuri@example.org" in here.text
            [group] = client.get_eperson_memberships(person).objects
            assert group.name == "Zebra keepers"
            await here.press("escape")

            # The group administers a collection
            await here.press("3")
            await go_to(here, "Test community")
            await here.press("space")
            await go_to(here, "Test collection")
            await choose(here, "Roles")
            await here.press("enter", "enter")
            assert "Administrators of Test collection" in here.text
            await here.press("a", "down", "enter")
            await here.type("Zebra")
            await here.pilot.pause(0.5)
            await here.settle()
            await here.press("enter", "enter", "escape")
            assert "1 in the group" in here.text
            await here.press("delete", "up", "enter")
            assert "1 in the group" not in here.text
            await here.press("escape")

            await here.press("5")
            for name, about in (("Zebra keepers", "Groups"), ("Zuri Zebra", "People")):
                await here.point("#sections", about)
                await find(here, name)
                await here.press("delete", "up", "enter")
            assert client.find_eperson_by_email("zuri@example.org") is None
            assert not client.find_eperson_groups("Zebra keepers").objects

            await here.point("#sections", "Metadata schemas")
            await here.press("enter", "a")
            await fill_boxes(here, prefix="zebra", namespace="http://example.org/zebra/")
            await here.point("#sections", "Metadata fields")
            await here.press("enter", "a")
            await fill_boxes(here, name="zebra.stripes.count", note="How many")
            await find(here, "zebra.stripes.count")
            await here.press("enter")
            await fill_boxes(here, note="How many it has")
            assert "How many it has" in here.text
            await here.press("delete", "up", "enter")
            await here.point("#sections", "Metadata schemas")
            await find(here, "zebra")
            await here.press("delete", "up", "enter")
            assert "zebra" not in [schema.prefix for schema in client.iterate(client.get_metadata_schemas())]

            await here.point("#sections", "File formats")
            await here.press("enter", "a")
            await fill_boxes(here, name="Zebra pattern", mimetype="application/x-zebra", extensions="zbr, zebra")
            await find(here, "Zebra pattern")
            await here.press("enter")
            await fill_boxes(here, support="SUPPORTED")
            assert "zbr, zebra" in here.text
            await here.press("delete", "up", "enter")
            assert here.notices[-1] == "Zebra pattern was deleted"


async def collection_of_tests(here) -> None:
    await here.press("3")
    await go_to(here, "Test community")
    if "Test collection" not in here.text:
        await here.press("space")
    await go_to(here, "Test collection")
    await here.pilot.pause(0.3)
    await here.settle()


async def has_ended(here) -> None:
    """Wait for the process on the screen, because a busy server can take long."""
    for _ in range(100):
        if "The script has completed" in here.text:
            return
        await here.pilot.pause(0.2)
    raise AssertionError(here.text)


async def test_runs_scripts_on_the_content(terminal, folder, tmp_path):
    async with terminal(SERVER) as here:
        with DSpaceClient(SERVER) as client:
            client.login("admin@example.org", "admin")
            await log_in(here, "admin@example.org", "admin")

            # The metadata goes out, changes in a spreadsheet and comes back
            await collection_of_tests(here)
            await choose(here, "Export the metadata")
            await here.press("enter")
            await has_ended(here)
            await here.press("enter")
            [table] = folder.glob("*.csv")
            text = table.read_text(encoding="utf-8")
            assert "Zebrafish study 03" in text
            (tmp_path / "changed.csv").write_text(text.replace("study 03", "study number three"), encoding="utf-8")
            await here.press("escape", "5")
            await here.point("#sections", "Processes")
            await here.press("enter", "a")
            await here.type("metadata-import")
            await here.pilot.pause(0.5)
            await here.settle()
            await here.press("enter", "enter")
            await fill_boxes(here, p_f=str(tmp_path / "changed.csv"))
            assert "Zebrafish study number three" in here.text
            assert "metadata-import" in here.text
            await here.press("delete", "up", "enter")
            assert "was deleted" in here.notices[-1]

            # The items go out in a ZIP file, which another collection takes
            community = next(
                one for one in client.iterate(client.get_top_communities()) if one.name == "Test community"
            )
            other = client.create_collection({"dc.title": "Other zebras"}, community)
            await here.press("3", "r")
            await collection_of_tests(here)
            await choose(here, "Export it with its files")
            await fill_boxes(here, migrate=True)
            await has_ended(here)
            await here.press("enter")
            [archive] = folder.glob("*.zip")
            await here.press("escape")
            await go_to(here, "Other zebras")
            await here.pilot.pause(0.3)
            await here.settle()
            await choose(here, "Import items")
            await fill_boxes(here, file=str(archive))
            assert client.search(scope=other, dso_type="item").page.totalElements == 0
            await here.press("escape")
            await choose(here, "Import items")
            await fill_boxes(here, file=str(archive), check=False)
            await has_ended(here)
            await here.press("escape", "r")
            await go_to(here, "Other zebras")
            await here.pilot.pause(0.3)
            await here.settle()
            assert "Zebrafish study" in here.text

            # Nobody opens the files before a date
            day = date.today() + timedelta(days=30)
            await choose(here, "Change who can open its files")
            await fill_boxes(here, who="embargo", date=str(day))
            await has_ended(here)
            [striped] = [
                hit.object
                for hit in client.search(scope=other, dso_type="item", size=50).hits
                if hit.object.name == "Zebrafish study 21"
            ]
            [originals] = [one for one in client.get_item_bundles(striped).objects if one.name == "ORIGINAL"]
            [file] = client.get_bundle_bitstreams(originals).objects
            assert [policy.startDate for policy in client.get_resource_policies(file).objects] == [day]


async def test_shows_how_the_system_is(terminal):
    async with terminal(SERVER) as here:
        with DSpaceClient(SERVER) as client:
            client.login("admin@example.org", "admin")
            await log_in(here, "admin@example.org", "admin")
            await here.press("5")
            await here.point("#sections", "Health")
            await here.press("enter")
            assert "Database" in here.text
            await here.press("enter")
            assert "Java version" in here.text
            await here.press("escape")

            await here.point("#sections", "Alert")
            await here.press("enter", "a")
            await fill_boxes(here, message="The zebras are asleep", active=True, until="2999-01-31 18:00")
            assert "The zebras are asleep" in here.text
            await here.press("1", "r")
            assert "⚠ The zebras are asleep" in here.text
            await here.press("5", "a")
            await fill_boxes(here, active=False, until="")
            assert not client.get_active_alerts().objects

            await here.press("1", "t")
            assert "The most visited items" in here.text
            await here.press("escape", "enter", "t")
            assert "Statistics: Zebrafish" in here.text
            assert "Downloads" in here.text


# The other systems are the ones in docker/services.py


def an_event(item, topic: str, **message: str) -> dict:
    """What OpenAIRE says about an item, as the server imports it."""
    about = {"originalId": f"oai:www.openstarts.units.it:{item.handle}", "title": item.name}
    return {**about, "topic": topic, "trust": 0.9, "message": message}


async def again_until(here, text: str, *keys: str) -> None:
    """Load the screen again until it has a text, because the index of the server takes a moment."""
    for _ in range(60):
        if text in here.text:
            return
        await here.pilot.pause(0.5)
        await here.press("r", *keys)
    raise AssertionError(here.text)


@pytest.fixture
def admin():
    with DSpaceClient(SERVER) as client:
        client.login("admin@example.org", "admin")
        yield client


@pytest.fixture
def studies(admin):
    """A community with collections of publications, projects and people."""
    community = admin.create_community({"dc.title": "Studies"})
    kinds = {"Publication": "Articles", "Project": "Projects", "Person": "Researchers"}
    collections = {
        kind: admin.create_collection({"dc.title": name, "dspace.entity.type": kind}, community)
        for kind, name in kinds.items()
    }
    yield {**collections, None: admin.create_collection({"dc.title": "Everything else"}, community)}
    admin.delete_community(community)


def needs_dspace_8(client) -> None:
    if client.api_info.dspaceVersion.startswith("DSpace 7"):
        pytest.skip("DSpace 7 doesn't have it")


def run(client, *script) -> None:
    process = client.wait_for_process(client.run_script(*script), timeout=60, interval=0.5)
    assert process.processStatus == "COMPLETED", client.get_process_output(process)


async def choose_found(here, text: str) -> None:
    """Look for something in the window that is open, and choose it."""
    here.app.screen.query_one("Input").value = text
    await here.pilot.pause(0.5)
    await here.settle()
    await here.point("OptionList", text)
    await here.press("enter")


async def test_improves_the_items(terminal, admin, studies):
    needs_dspace_8(admin)
    # DSpace 8 and 9 don't take the kind of the collection, and only a publication can have a project
    night = {"dc.title": "Reefs at night", "dspace.entity.type": "Publication"}
    item = admin.create_item(night, studies["Publication"])
    admin.create_item({"dc.title": "Reef watch", "dspace.entity.type": "Project"}, studies["Project"])
    events = [
        an_event(item, "ENRICH/MISSING/ABSTRACT", **{"abstracts[0]": "They glow."}),
        an_event(item, "ENRICH/MISSING/PROJECT", **{"projects[0].title": "Reef watch"}),
    ]
    run(admin, "import-openaire-events", None, {"-f": ("events.json", json.dumps(events).encode())})
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Quality assurance")
        await again_until(here, "Missing projects")
        here.app.open_item(item)
        await here.settle()
        await choose(here, "What waits for a decision")
        await here.point("#form", "They glow.")
        await here.press("enter", "enter")
        assert admin.get_item(item).metadata["dc.description.abstract"][0].value == "They glow."
        await here.point("#form", "Reef watch")
        await here.press("enter")
        await here.point("OptionList", "Choose a project")
        await here.press("enter")
        await choose_found(here, "Reef watch")
        assert "Link the item to Reef watch" in here.text
        await here.press("enter")
        assert "Nothing waits for a decision here." in here.text

        # A reader asks for something that only the managers can do
        await here.app.log_in(lambda client: client.login("reader@example.org", "Reader-password-1"))
        await here.app.settle()
        await here.settle()
        here.app.open_item(item)
        await here.settle()
        await choose(here, "Ask to withdraw it")
        await here.type("It has a mistake")
        await here.press("ctrl+s")
        assert "waits for the managers" in here.notices[-1]
        # What was open under it loads again for who is logged in now
        await here.app.log_in(lambda client: client.login("admin@example.org", "admin"))
        await here.app.settle()
        await here.settle()
        await here.app.push_screen(EventsScreen("home", item=item))
        await here.settle()
        await again_until(here, "It has a mistake")
        await here.press("enter")
        await here.point("OptionList", "Withdraw the item")
        await here.press("enter", "up", "enter")
        assert admin.get_item(item).withdrawn


async def test_takes_a_suggested_publication(terminal, admin, studies):
    needs_dspace_8(admin)
    person = admin.create_item({"dc.title": "Doe, Zelda", "dspace.entity.type": "Person"}, studies["Person"])
    script = ("import-loader-suggestions", {"-l": "openaire", "-s": person.uuid})
    if admin.api_info.dspaceVersion.startswith("DSpace 8"):
        script = ("import-openaire-suggestions", {"-s": person.uuid})
    async with terminal(SERVER) as here:
        for _ in range(20):
            # The script only sees who is in the index of the search
            run(admin, *script)
            if admin.find_suggestion_targets(person).objects:
                break
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Suggested publications")
        await again_until(here, "Doe, Zelda")
        await here.point("#records", "Doe, Zelda")
        await here.press("enter")
        assert "100% · 2020 · Doe, Zelda" in here.text
        await here.press("enter", "enter")
        await choose_found(here, "Articles")
        assert "Suggested publication" in here.text
        assert "Articles" in here.text
        admin.delete_submission(here.app.screen.submission)


async def test_asks_another_service_for_a_review(terminal, admin, studies, tmp_path):
    needs_dspace_8(admin)
    for service in admin.get_notify_services(size=100).objects:
        admin.delete_notify_service(service)
    (tmp_path / "text.txt").write_text("words")
    async with terminal(SERVER, size=(150, 60)) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Notify services")
        await here.press("enter", "a")
        inbox = "http://services:9000/inbox"
        await fill_boxes(here, name="Open Reviews", ldnUrl=inbox, lowerIp="0.0.0.0", upperIp="255.255.255.255")
        await here.point("#form", "Review ")
        await here.press("enter")
        await fill_boxes(here, when="asked")
        assert "When someone asks for it in a submission" in here.text

        submission = admin.create_submission(studies[None])
        fields = {"dc.title": "Shells", "dc.date.issued": "2026", "dc.type": "Article"}
        await here.app.push_screen(SubmissionScreen(submission))
        await here.settle()
        await here.point("#form", "Review ")
        await here.press("enter", "enter")
        assert "Open Reviews" in here.text
        submission = admin.fill_submission(admin.get_submission(submission), fields)
        submission = admin.upload_submission_file(submission, b"words", "text.txt")
        item = admin.get_submission_item(submission)
        admin.submit(admin.accept_submission_license(submission))

        await here.press("escape", "escape")
        await here.point("#sections", "Notify messages")
        await again_until(here, "Shells")
        await again_until(here, "done")
        await here.point("#records", "Shells")
        await here.press("enter")
        for text in ("Offer, review", "Open Reviews", "Shells"):
            assert text in here.text
        here.app.open_item(item)
        await here.settle()
        await again_until(here, "Review: Open Reviews")
        await here.press("escape", "escape")
        await here.point("#sections", "Notify services")
        await here.press("enter", "delete", "up", "enter")
        assert admin.get_notify_services().objects == []


async def test_copies_items_from_another_repository(terminal, admin, studies):
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("3")
        await go_to(here, "Studies")
        await here.press("space")
        await go_to(here, "Projects")
        await here.pilot.pause(0.3)
        await here.settle()
        await choose(here, "Copy items from another repository")
        await here.press("enter")
        await fill_boxes(here, source="http://services:9000/oai", set="books")
        assert "There is no answer at this address" in here.text
        await fill_boxes(here, set="articles")
        assert "Simple Dublin Core" in here.text
        await here.press("n", "enter")
        await has_ended(here)
        await here.press("escape")
        assert str(date.today().year) in here.text
        await here.press("delete", "up", "enter")
        assert "No other repository" in here.text
        await here.press("escape")
        await go_to(here, "Projects")
        await again_until(here, "Harvested publication")


@pytest.fixture
def no_profile(admin):
    me = admin.get_current_user()

    def take_out() -> None:
        # Without its item too, or the next login would make it the profile again
        with suppress(DSpaceApiError):
            item = admin.get_profile_item(me)
            admin.delete_profile(me)
            admin.delete_item(item)

    take_out()
    yield
    take_out()


async def test_a_profile_that_goes_to_orcid(terminal, admin, studies, no_profile, monkeypatch):
    # The simulated ORCID takes the ORCID iD as the code
    monkeypatch.setattr("dspace_tui.orcid.wait_for_answer", lambda *_: "0000-0002-1825-0097")
    me = admin.get_current_user()
    person = {"dc.title": "Admin, Zoe", "dspace.entity.type": "Person", "person.email": me.email}
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        # With this item before the login, the server would already make it the profile
        item = admin.create_item(person, studies["Person"])
        await here.press("l")
        await here.point("OptionList", "Your researcher profile")
        await here.press("enter")
        for _ in range(60):
            await here.press("enter")
            if "Admin, Zoe" in here.text:
                break
            # The index doesn't have the item yet
            await here.press("escape")
            await here.pilot.pause(0.5)
        await here.point("OptionList", "Admin, Zoe")
        await here.press("enter")
        assert "Not connected" in here.text
        await here.point("#form", "Your ORCID iD")
        await here.press("enter")
        assert "0000-0002-1825-0097" in here.text
        await here.point("#form", "When it is sent")
        await here.press("enter")
        await fill_boxes(here, biographical=True)
        assert "Names, country and keywords" in here.text
        words = [
            MetadataPatch(op="add", path="/metadata/dc.subject/-", value=Metadata(value=word))
            for word in ("Sea", "Sun")
        ]
        admin.update_item_metadata(item, words)
        await here.press("r")
        assert "Waiting to go to ORCID (2)" in here.text
        await here.point("#form", "Add Sea")
        await here.press("enter")
        assert here.notices[-1] == "It is in ORCID now"
        await here.point("#form", "Add Sun")
        await here.press("delete")
        assert "Waiting to go to ORCID (0)" in here.text
        await here.point("#form", "Your ORCID iD")
        await here.press("delete", "up", "enter")
        assert "Not connected" in here.text


async def test_gives_a_doi(terminal, admin, studies):
    item = admin.create_item({"dc.title": "Waves"}, studies["Publication"])
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        here.app.open_item(item)
        await here.settle()
        await choose(here, "Give it a DOI")
        assert "10.5072/dspace/" in here.text


@pytest.fixture
def ice(admin):
    """Two people of an institute, and what they wrote."""
    community = admin.create_community({"dc.title": "Ice"})

    def collection(kind: str):
        return admin.create_collection({"dc.title": kind, "dspace.entity.type": kind}, community)

    def add(place, title: str, **metadata):
        kind = place.name
        return admin.create_item(
            {"dc.title": title, "dspace.entity.type": kind} | {k.replace("_", "."): v for k, v in metadata.items()},
            place,
        )

    people, units, publications = (collection(kind) for kind in ("Person", "OrgUnit", "Publication"))
    maja = add(people, "Lind, Maja", person_familyName="Lind", person_givenName="Maja", person_jobTitle="Glaciologist")
    rafa = add(people, "Costa, Rafael", person_familyName="Costa", person_givenName="Rafael")
    unit = add(units, "Institute of Ice", organization_legalName="Institute of Ice")
    editor = Metadata(value="Institute of Ice", authority=unit.uuid, confidence=600)
    works = [
        add(publications, f"Ice year {year}", dc_date_issued=str(year), dc_contributor_editor=[editor])
        for year in range(2015, 2022)
    ]
    kinds = {kind.id: kind.label for kind in admin.get_entity_types(size=100).objects}

    def relation(name: str, *between: str):
        for one in admin.get_relationship_types(size=100).objects:
            sides = [kinds[int(one.links[side].href.rsplit("/", 1)[-1])] for side in ("leftType", "rightType")]
            if one.leftwardType == name and sides == list(between):
                return one
        raise AssertionError(name)

    wrote = relation("isAuthorOfPublication", "Publication", "Person")
    admin.create_relationship(wrote, works[0], rafa)
    for work in works:
        admin.create_relationship(wrote, work, maja)
    admin.create_relationship(relation("isOrgUnitOfPerson", "Person", "OrgUnit"), maja, unit)
    yield {"maja": maja, "rafa": rafa, "unit": unit, "works": works}
    admin.delete_community(community)


async def test_goes_from_one_item_to_the_ones_related_to_it(terminal, admin, ice):
    async with terminal(SERVER) as here:
        here.app.open_item(admin.get_item(ice["maja"]))
        await here.settle()
        await again_until(here, "Publications as author  7")
        assert "Person" in here.text and "Glaciologist" in here.text
        assert "Organizations  1" in here.text
        await here.point("#related", "All 7")
        await here.press("enter")
        assert "1-7 of 7" in here.text and "Ice year 2015" in here.text
        await here.point("#results", "Ice year 2015")
        await here.press("enter")
        # In the order of the publication, and with what only the metadata says
        lines = here.text.splitlines()
        first = next(place for place, line in enumerate(lines) if "Authors  2" in line)
        assert "Costa, Rafael" in lines[first + 1] and "Lind, Maja" in lines[first + 2]
        assert "Linked in the metadata  1" in here.text
        await here.click_on("Costa, Rafael")
        assert here.app.screen.item.uuid == ice["rafa"].uuid
        assert "Publications as author  1" in here.text


async def test_searches_in_one_kind_of_item(terminal, ice):
    async with terminal(SERVER) as here:
        await here.press("slash")
        await here.type("ice")
        await here.press("enter")
        await again_until(here, "Kind of item")
        await here.point("#filters", "Organization")
        await here.press("enter")
        assert "1-1 of 1" in here.text and "Institute of Ice" in here.text
        await here.press("s")
        assert "Founding date" in here.text


# Versions, relationships, other collections, logos and item templates


async def open_the_item(here, item) -> None:
    here.app.open_item(item)
    await here.settle()


async def test_a_new_version(terminal, admin, studies):
    first = admin.create_item({"dc.title": "Dunes", "dc.date.issued": "2020", "dc.type": "Article"}, studies[None])
    async with terminal(SERVER, size=(150, 60)) as here:
        await log_in(here, "admin@example.org", "admin")
        await open_the_item(here, first)
        await choose(here, "Versions")
        assert "This item has only one version." in here.text
        await here.press("a")
        await here.type("With new tables")
        await here.press("enter")
        draft = here.app.screen
        assert isinstance(draft, SubmissionScreen)
        submission = admin.fill_submission(draft.submission, {"dc.title": "Dunes, with tables"})
        await here.press("escape")
        assert "not in the repository yet" in here.text
        # Only one at a time
        assert "New version" not in here.text
        await here.point("#form", "Version 2")
        await here.press("enter", "enter")
        assert isinstance(here.app.screen, SubmissionScreen)

        admin.upload_submission_file(submission, b"a table", name="table.txt")
        admin.submit(admin.accept_submission_license(admin.get_submission(submission)))
        await here.press("escape", "r")
        assert "the newest · With new tables" in here.text
        assert "not in the repository yet" not in here.text
        assert "New version" in here.text
        await here.press("escape")
        assert "1. There is a newer one, 2" in here.text

        await here.press("v")
        await here.point("#form", "Version 2")
        await here.press("enter", "enter")
        assert "Dunes, with tables" in here.text and "2, the newest" in here.text
        await here.press("v")
        await here.point("#form", "Version 1")
        await here.press("enter")
        await here.point("OptionList", "Say what is different")
        await here.press("enter")
        await here.type("As it was printed")
        await here.press("enter")
        assert "As it was printed" in here.text
        # Without the newest one, the searches find the one before it
        await here.point("#form", "Version 2")
        await here.press("delete", "up", "enter")
        assert here.app.screen.query("#files") or "Version 1" in here.text
    versions = admin.get_versions(admin.get_version_history(admin.get_item_version(first))).objects
    assert [one.version for one in versions] == [1]


async def test_readers_see_the_versions(terminal, admin, studies):
    first = admin.create_item({"dc.title": "Dunes", "dc.date.issued": "2020", "dc.type": "Article"}, studies[None])
    admin.create_version(first, "Not ready")
    async with terminal(SERVER) as here:
        await open_the_item(here, first)
        await here.press("v")
        assert "Version 1" in here.text and "the newest" in here.text
        assert "New version" not in here.text
        assert "Not ready" not in here.text


async def test_relates_a_person_to_a_publication(terminal, admin, studies):
    book = admin.create_item({"dc.title": "Tides", "dspace.entity.type": "Publication"}, studies["Publication"])
    for name in ("Moon", "Wave"):
        names = {"dc.title": f"{name}, Ana", "person.familyName": name, "person.givenName": "Ana"}
        admin.create_item({**names, "dspace.entity.type": "Person"}, studies["Person"])

    def names() -> list[str]:
        return [value.value for value in (admin.get_item(book).metadata or {}).get("dc.contributor.author", [])]

    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await open_the_item(here, book)
        await choose(here, "Related items")
        assert "Nothing is related to this item yet." in here.text
        for name in ("Moon", "Wave"):
            await here.press("a")
            await here.point("OptionList", "Authors")
            await here.press("enter")
            await choose_found(here, name)
        assert names() == ["Moon, Ana", "Wave, Ana"]
        await here.point("#form", "Wave")
        await here.press("K")
        assert names() == ["Wave, Ana", "Moon, Ana"]
        await here.press("delete", "enter")
        assert "Wave" not in here.text
        assert sorted(names()) == ["Moon, Ana", "Wave, Ana"]
        await here.point("#form", "Moon")
        await here.press("delete", "down", "enter")
        assert names() == ["Wave, Ana"]
        await here.press("escape")
        assert "Wave, Ana" in here.text


async def test_shows_an_item_in_another_collection(terminal, admin, studies):
    book = admin.create_item({"dc.title": "Maps of the dunes"}, studies[None])
    # The server can have others with a usual name
    shelf = admin.create_collection({"dc.title": "Shelf of the dunes"}, admin.get_collection_parent(studies[None]))
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await open_the_item(here, book)
        await choose(here, "Other collections")
        await here.press("a")
        await choose_found(here, "Shelf of the dunes")
        assert here.notices == [] and "Shelf of the dunes" in here.text
        assert [one.uuid for one in admin.get_collection_mapped_items(shelf).objects] == [book.uuid]

        await here.app.push_screen(MappedItemsScreen(shelf, "communities"))
        await here.settle()
        await here.point("#form", "Maps of the dunes")
        await here.press("delete", "up", "enter")
        assert "No items of other collections" in here.text
        await here.press("a")
        await choose_found(here, "Maps of the dunes")
        assert "Maps of the dunes" in here.text
        await here.press("escape", "r")
        await here.point("#form", "Shelf of the dunes")
        await here.press("delete", "up", "enter")
        assert not admin.get_item_mapped_collections(book).objects


async def test_finds_what_was_withdrawn(terminal, admin, studies):
    for title in ("Lost dunes", "Hidden dunes"):
        item = admin.create_item({"dc.title": title}, studies[None])
        if title == "Lost dunes":
            admin.withdraw_item(item)
        else:
            admin.set_item_discoverable(item, False)
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Withdrawn or hidden")
        await find(here, "dunes")
        await again_until(here, "Hidden dunes")
        await again_until(here, "Lost dunes")
        await here.point("#records", "Lost dunes")
        await here.press("enter")
        await choose(here, "Put it back")
        await here.press("escape")
        await again_until(here, "1-1 of 1")


async def test_what_new_items_start_with(terminal, admin, studies):
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(TemplateScreen(studies[None], "communities"))
        await here.settle()
        for field, value in (("dc.publisher", "Museum of the dunes"), ("dc.type", "Article")):
            await here.press("a")
            await here.type(f"{field}\n{value}")
            await here.press("ctrl+s")
        assert "Museum of the dunes" in here.text
        submission = admin.create_submission(studies[None])
        assert "Museum of the dunes" in str(submission.sections)
        await here.press("x", "up", "enter")
        assert "New items start with nothing filled in." in here.text
        assert admin.get_collection_item_template(studies[None]) is None


async def test_a_logo(terminal, admin, studies, tmp_path):
    (tmp_path / "logo.png").write_bytes(PICTURE)
    collection = studies[None]
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        for _ in range(2):
            await change_logo(here.app.screen, collection, lambda: None)
            await here.settle()
            if admin.get_collection_logo(collection):
                await here.press("enter")
            here.app.screen.query_one("Input").value = str(tmp_path / "logo.png")
            here.app.screen.query_one("Input").focus()
            await here.press("enter")
            assert admin.get_bitstream_content(admin.get_collection_logo(collection)) == PICTURE
        await change_logo(here.app.screen, collection, lambda: None)
        await here.settle()
        await here.press("down", "enter", "up", "enter")
        assert admin.get_collection_logo(collection) is None


# Submissions that start from something, and what goes in them


async def import_from(here, option: str) -> None:
    await log_in(here, "admin@example.org", "admin")
    await here.press("4", "i")
    await here.point("OptionList", option)
    await here.press("enter")


async def test_starts_from_a_file(terminal, admin, studies, tmp_path):
    (tmp_path / "one.bib").write_text("@article{x, title={The tides}, author={Doe, Jane}, year={2020}, journal={J}}")
    async with terminal(SERVER, size=(150, 60)) as here:
        await import_from(here, "A file of this computer")
        here.app.screen.query_one("Input").value = str(tmp_path / "one.bib")
        await here.press("enter")
        await choose_found(here, "Everything else")
        assert "The tides" in here.text and "Doe, Jane" in here.text and "one.bib" in here.text

        await here.point("#form", "License for the readers")
        await here.press("enter")
        await here.point("OptionList", "CC0")
        await here.press("enter")
        assert "publicdomain/zero" in admin.get_submission(here.app.screen.submission).sections["cclicense"]["uri"]
        await here.press("enter")
        await here.point("OptionList", "Creative Commons")
        await here.press("enter")
        while here.app.screen.query("OptionList") and not isinstance(here.app.screen, SubmissionScreen):
            await here.point("OptionList", "No")
            await here.press("enter")
        assert "NonCommercial" in here.text
        admin.delete_submission(here.app.screen.submission)


async def test_starts_from_crossref(terminal, admin, studies):
    async with terminal(SERVER) as here:
        await import_from(here, "Publications from another service")
        await here.point("OptionList", "Crossref")
        await here.press("enter")
        await here.type("tides")
        await here.press("enter")
        assert "The tides of the south  Doe, Jane · 2021" in here.text
        await here.press("enter", "enter")
        await choose_found(here, "Articles")
        assert "The tides of the south" in here.text and "2021-05" in here.text
        admin.delete_submission(here.app.screen.submission)


async def test_the_authors_of_a_submission_are_people(terminal, admin, studies):
    for name in ("Moon", "Wave"):
        names = {"dc.title": f"{name}, Ana", "person.familyName": name, "person.givenName": "Ana"}
        admin.create_item({**names, "dspace.entity.type": "Person"}, studies["Person"])
    submission = admin.create_submission(studies["Publication"])
    item = admin.get_submission_item(submission)

    def authors() -> list[str]:
        return [value.value for value in admin.get_submission(submission).metadata.get("dc.contributor.author", [])]

    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(SubmissionScreen(submission))
        await here.settle()
        await here.point("#form", "Author")
        await here.press("enter")
        await here.type("Berg, Ida")
        for name in ("Moon", "Wave"):
            await here.press("ctrl+l")
            await choose_found(here, name)
        await here.press("ctrl+s")
        assert authors() == ["Berg, Ida", "Moon, Ana", "Wave, Ana"]
        assert len(admin.get_item_relationships(item).objects) == 2
        await here.press("enter")
        here.app.screen.query_one("TextArea").text = "Wave, Ana\nBerg, Ida"
        await here.press("ctrl+s")
        assert authors() == ["Wave, Ana", "Berg, Ida"]
        assert len(admin.get_item_relationships(item).objects) == 1
    admin.delete_submission(submission)


async def test_acts_as_someone_else(terminal, admin, studies):
    person = admin.create_eperson("acted@example.org", "Pat", "Actor")
    group = admin.create_eperson_group("Actors")
    admin.add_group_member(group, person)
    admin.create_resource_policy(studies[None], PolicyAction.ADD, group=group)
    try:
        async with terminal(SERVER) as here:
            await log_in(here, "admin@example.org", "admin")
            await here.press("l")
            await here.point("OptionList", "Act as someone else")
            await here.press("enter")
            await choose_found(here, "Actor")
            await here.press("enter")
            assert "Acting as Pat Actor" in here.text
            assert "5 Admin" not in here.text
            await here.press("4", "a")
            await choose_found(here, "Everything else")
            assert "Acting as Pat Actor" in here.text
            submission = here.app.screen.submission
            assert admin.get_submission_submitter(submission).uuid == person.uuid
            await here.press("ctrl+b")
            assert "Acting as" not in here.text and "5 Admin" in here.text
            assert "Person: Pat Actor" in here.text
            admin.delete_submission(submission)
    finally:
        admin.delete_eperson(person)
        admin.delete_eperson_group(group)


async def test_a_field_with_others_inside(terminal, admin, studies):
    submission = admin.create_submission(studies[None])

    def values(name: str) -> list[str]:
        return [value.value for value in admin.get_submission(submission).metadata.get(name, [])]

    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(SubmissionScreen(submission))
        await here.settle()
        await here.point("#form", "Editors")
        if admin.api_info.dspaceVersion.startswith(("DSpace 7", "DSpace 8", "DSpace 9")):
            assert "Only in the web" in here.text
            return
        await here.press("enter")
        for name, place in (("Ray, Lia", "Institute of Light"), ("Zimmer, Zoe", "")):
            await here.point("FormList", "+ Add one")
            await here.press("enter")
            for label, text in (("Editor", name), ("Affiliation", place)):
                await here.point("FormList", label)
                await here.press("enter")
                await here.type(text)
                await here.press("enter")
            await here.press("ctrl+s")
        await here.press("ctrl+s")
        assert "Ray, Lia (Institute of Light); Zimmer, Zoe" in here.text
        assert values("dc.contributor.editor") == ["Ray, Lia", "Zimmer, Zoe"]
        assert values("oairecerif.editor.affiliation") == ["Institute of Light", NOTHING]
        await here.press("enter", "delete", "ctrl+s")
        assert values("oairecerif.editor.affiliation") == [NOTHING]
        await here.press("enter", "delete", "ctrl+s")
        assert values("dc.contributor.editor") == values("oairecerif.editor.affiliation") == []


async def test_goes_through_the_lists(terminal):
    async with terminal(SERVER) as here:
        await here.press("b")
        await here.point("OptionList", "Authors")
        await here.press("enter")
        await here.press("f")
        await here.type("zi")
        await here.press("enter")
        assert "Zimmer, Zoe" in here.text and "1-1 of 1" in here.text
        await here.press("enter")
        assert "Zebrafish study" in here.text
        await here.press("b")
        await here.point("OptionList", "Titles")
        await here.press("enter", "s")
        assert "Zebrafish study" in here.text
        await here.press("b")
        await here.point("OptionList", "Subject categories")
        await here.press("enter")
        assert "NATURAL SCIENCES" in here.text


async def test_replaces_a_file(terminal, admin, studies, tmp_path):
    (tmp_path / "new.txt").write_text("the new one")
    item = admin.create_item({"dc.title": "A thesis with a wrong file"}, studies[None])
    bundle = admin.create_bundle(item)
    old = admin.upload_bitstream(bundle, b"old", name="old.txt", metadata={"dc.description": "The text"})
    me = admin.get_current_user()
    if not admin.get_authorizations_of_objects([old], me, ["canReplaceBitstreamAdmin"]).objects:
        pytest.skip("Only DSpace 10 has it")
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(FilesScreen(item, "communities"))
        await here.settle()
        await here.press("enter")
        await here.point("OptionList", "Put a new file in its place")
        await here.press("enter")
        here.app.screen.query_one("Input").value = str(tmp_path / "new.txt")
        await here.press("enter", "enter")
        assert "new.txt" in here.text
    [new] = admin.get_bundle_bitstreams(bundle).objects
    assert (new.name, new.metadata["dc.description"][0].value) == ("new.txt", "The text")
    assert new.uuid != old.uuid
    assert admin.get_bitstream_content(new) == b"the new one"


# The texts of the site


@pytest.fixture
def texts(admin):
    """Takes out the ones that the test wrote."""
    yield
    [site] = admin.get_sites().objects
    fields = [name for name in site.metadata if name in ("dc.rights", "dspace.cms.home-news")]
    admin.update_site_metadata(site, [MetadataPatch(op="remove", path=f"/metadata/{name}") for name in fields])


async def test_writes_the_agreement_and_asks_everyone_again(terminal, admin, texts):
    me = admin.get_current_user()
    accepted = "dspace.agreements.end-user"
    admin.update_eperson_metadata(me, [MetadataPatch(op="add", path=f"/metadata/{accepted}", value={"value": "true"})])
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("5")
        await here.point("#sections", "Texts of the site")
        await here.press("enter")
        await here.point("#records", "User agreement")
        await here.press("enter", "a")
        here.app.screen.query_one("TextArea").text = "# Be kind"
        here.app.screen.query_one("Input").value = "en"
        await here.press("ctrl+s")
        assert "Ask everyone again" in here.text
        await here.press("up", "enter")
        [value] = (await here.app.client.get_sites()).objects[0].metadata["dc.rights"]
        assert (value.value, value.language) == ("# Be kind", "en")
    for _ in range(60):
        if accepted not in admin.get_current_user().metadata:
            return
        time.sleep(0.5)
    raise AssertionError("The person doesn't have to accept it again")


async def test_exports_what_a_search_found(terminal, admin, studies):
    for name in ("Rivers, and their water", "Mountains"):
        admin.create_item({"dc.title": name}, studies[None])
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("2")
        search = here.app.screen
        search.scope = studies[None]
        search.query_one("#query").value = "water OR mountains"
        words = SearchFilter(name="title", value="rivers, their", operator="contains")
        await here.press("escape")
        for _ in range(40):
            search.filters = [(words, "Title")]
            await here.press("r")
            if search.total == 1:
                break
            await here.pilot.pause(0.5)
        await here.press("e", "enter", "enter")
        for _ in range(60):
            if "metadataExportSearch.csv" in here.text:
                break
            await here.pilot.pause(0.5)
            await here.settle()
        process = here.app.screen.process
    [file] = [one for one in admin.get_process_files(process).objects if one.name.endswith(".csv")]
    written = admin.get_bitstream_content(file).decode()
    assert "Rivers, and their water" in written
    assert "Mountains" not in written


async def test_moves_and_follows_a_submission(terminal, admin, studies):
    group = admin.create_eperson_group("Supervisors of the tests")
    other = admin.create_collection({"dc.title": "Moved here"}, admin.get_collection_parent(studies[None]))
    submission = admin.create_submission(studies[None])
    item = admin.get_submission_item(submission)
    try:
        async with terminal(SERVER) as here:
            await log_in(here, "admin@example.org", "admin")
            await here.app.push_screen(SubmissionScreen(submission))
            await here.settle()
            await here.press("m")
            await choose_found(here, "Moved here")
            await here.settle()
            assert "Moved here" in here.text
            await here.press("escape")
            await here.app.push_screen(SupervisionScreen(item, "admin"))
            await here.settle()
            for option, way in (("They see it and change it", "EDITOR"), ("They see it", "OBSERVER")):
                await here.press("a")
                await choose_found(here, "Supervisors of the tests")
                await here.point("OptionList", option)
                await here.press("enter")
                assert ("change it" in here.text) == (way == "EDITOR")
                assert "Supervisors of the tests" in here.text
                await here.press("delete", "enter")
                assert "No group follows this submission" in here.text
    finally:
        admin.delete_eperson_group(group)
    assert admin.get_submission_collection(submission).uuid == other.uuid


@pytest.mark.parametrize(("option", "kept"), [("Keep it in them", ["Moon, Ana"]), ("Take it out of them", [])])
async def test_what_others_keep_of_a_deleted_item(terminal, admin, studies, option, kept):
    book = admin.create_item({"dc.title": "Tides", "dspace.entity.type": "Publication"}, studies["Publication"])
    names = {"dc.title": "Moon, Ana", "person.familyName": "Moon", "person.givenName": "Ana"}
    person = admin.create_item({**names, "dspace.entity.type": "Person"}, studies["Person"])
    [authors] = [
        one for one in admin.get_relationship_types("Person").objects if one.leftwardType == "isAuthorOfPublication"
    ]
    admin.create_relationship(authors, book, person)
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await open_the_item(here, person)
        await choose(here, "Delete it")
        await here.point("OptionList", option)
        await here.press("enter")
        await here.press("up", "enter")
        assert "The item was deleted" in here.notices
    found = (admin.get_item(book).metadata or {}).get("dc.contributor.author", [])
    assert [value.value for value in found] == kept


async def test_who_opens_the_files_of_the_marked_items(terminal, admin, studies):
    items = [admin.create_item({"dc.title": f"Closed box {number}"}, studies[None]) for number in range(2)]
    files = [admin.upload_bitstream(admin.create_bundle(item), b"text", name="text.txt") for item in items]
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.press("2", "escape")
        here.app.screen.scope = studies[None]
        await again_until(here, "1-2 of 2")
        await here.press("a", "e")
        await here.point("OptionList", "Who can open the files of the 2 marked")
        await here.press("enter")
        here.app.screen.query_one("Select").value = "administrator"
        await here.press("ctrl+s")
        process = here.app.screen.process
    admin.wait_for_process(process, timeout=60, interval=0.5)
    for file in files:
        [policy] = [one for one in admin.get_resource_policies(file).objects if one.action == PolicyAction.READ]
        assert admin.get_policy_group(policy).name == "Administrator"


async def test_who_sees_a_value(terminal, admin, studies):
    needs_dspace_10(admin)
    names = {"dc.title": "Moon, Ana", "person.familyName": "Moon", "person.givenName": "Ana"}
    person = admin.create_item({**names, "dspace.entity.type": "Person"}, studies["Person"])

    def level() -> int | None:
        found = admin._request("GET", f"api/core/items/{person.uuid}").json()["metadata"]["person.email"]
        return found[0].get("securityLevel")

    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(MetadataScreen(person, "communities"))
        await here.settle()
        await here.press("a")
        here.app.screen.query_one("#field").value = "person.email"
        here.app.screen.query_one("TextArea").text = "ana@example.org"
        await here.press("ctrl+s")
        assert "ana@example.org  · restricted" in here.text
        assert level() == 1
        await here.press("v")
        await here.point("OptionList", "Everyone")
        await here.press("enter")
        assert "restricted" not in here.text
        assert level() == 0


def needs_dspace_10(client) -> None:
    if not client.api_info.dspaceVersion.startswith("DSpace 10"):
        pytest.skip("Only DSpace 10 has it")


@pytest.mark.parametrize("submitter", ["admin@example.org", "sue@example.org"])
async def test_who_sees_the_values_of_a_submission(terminal, admin, studies, deposits, submitter):
    needs_dspace_10(admin)
    group = admin.get_collection_role(studies["Person"], EndpointGroup.SUBMITTERS)
    group = group or admin.create_collection_role(studies["Person"], EndpointGroup.SUBMITTERS)
    admin.add_group_member(group, admin.find_eperson_by_email("sue@example.org"))
    with DSpaceClient(SERVER) as client:
        client.login(submitter, "admin" if submitter.startswith("admin") else "Reader-password-1")
        submission = client.create_submission(studies["Person"])
        item = client.get_submission_item(submission)

    def saved() -> list[tuple[str, int]]:
        found = admin._request("GET", f"api/core/items/{item.uuid}").json()["metadata"].get("person.email", [])
        return [(value["value"], value.get("securityLevel")) for value in found]

    async with terminal(SERVER) as here:
        await log_in(here, submitter, "admin" if submitter.startswith("admin") else "Reader-password-1")
        await here.app.push_screen(SubmissionScreen(submission))
        await here.settle()
        await fill_in(here, "Email", "ana@example.org")
        assert saved() == [("ana@example.org", 1)]
        # Who wrote it may not see its level any more, and can still change it
        await fill_in(here, "Email", ".br")
        assert saved() == [("ana@example.org.br", 1)]
        await here.point("#form", "Email")
        await here.press("v")
        await here.point("OptionList", "Everyone")
        await here.press("enter")
        assert saved() == [("ana@example.org.br", 0)]


async def test_edits_an_item_with_the_form(terminal, admin, studies):
    needs_dspace_10(admin)
    both = {"dc.title": ("Tides", "Marés"), "dc.subject": ("sea", "mar")}
    metadata = {
        name: [{"value": text, "language": language} for text, language in zip(texts, ("en", "pt_BR"), strict=True)]
        for name, texts in both.items()
    }
    item = admin.create_item({**metadata, "dc.date.issued": "2020", "dc.type": "Article"}, studies[None])
    admin.upload_bitstream(admin.create_bundle(item), b"words", name="tides.txt")

    def saved(name: str) -> list[tuple[str, str]]:
        path = f"api/core/items/{item.uuid}?projection=allLanguages"
        found = admin._request("GET", path).json()["metadata"].get(name, [])
        return [(value["value"], value["language"]) for value in found]

    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        here.app.open_item(item)
        await here.settle()
        await here.press("e")
        await here.point("OptionList", "Edit it with the form")
        await here.press("enter")
        assert "In the repository. What you" in here.text
        assert "tides.txt" in here.text and "Send" not in here.text
        # The form has room for one title, and the item has two
        await fill_in(here, "Title", " of the south")
        assert saved("dc.title") == [("Tides of the south", "en"), ("Marés", "pt_BR")]
        await here.point("#form", "Subject")
        await here.press("enter")
        here.app.screen.query_one("TextArea").text = "sea\nmares"
        await here.press("ctrl+s")
        assert saved("dc.subject") == [("sea", "en"), ("mares", "pt_BR")]
        await here.point("#form", "Title")
        await here.press("enter")
        here.app.screen.query_one("Input").value = ""
        await here.press("ctrl+s", "escape")
        assert "Tides of the south" not in here.text


async def test_the_address_of_a_page(terminal, admin, studies):
    needs_dspace_10(admin)
    names = {"dc.title": "Moon, Ana", "person.familyName": "Moon", "person.givenName": "Ana"}
    people = [admin.create_item({**names, "dspace.entity.type": "Person"}, studies["Person"]) for _ in range(2)]
    taken = f"ana-{people[0].uuid[:8]}"
    admin.update_item_metadata(
        people[0], [MetadataPatch(op=PatchOperation.ADD, path="/metadata/dspace.customurl", value=[{"value": taken}])]
    )
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(SubmissionScreen(admin.get_edit_item(people[1], "FULL")))
        await here.settle()

        async def write(last: str) -> None:
            await here.point("#form", "Last part")
            await here.press("enter")
            await fill_boxes(here, last=last)

        await write("ana moon?")
        assert "It can only have letters" in here.text
        await fill_boxes(here, last=taken)
        assert "Another item has it" in here.text
        await fill_boxes(here, last=f"{taken}-2")
        assert f"{taken}-2" in here.text
        await write(f"{taken}-3")
        assert admin.find_item_by_custom_url(f"{taken}-2").uuid == people[1].uuid
        await here.point("#form", "An old one")
        await here.press("delete")
        assert "An old one" not in here.text
        await write("")
        assert taken not in here.text


async def test_what_the_publisher_allows(terminal, admin, studies):
    submission = admin.create_submission(studies[None])
    async with terminal(SERVER, size=(140, 60)) as here:
        await log_in(here, "admin@example.org", "admin")
        await here.app.push_screen(SubmissionScreen(submission))
        await here.settle()
        assert "Policies of the publisher" in here.text and "It needs the ISSN" in here.text
        admin.fill_submission(submission, {"dc.identifier.issn": "1234-5679"})
        await here.press("r")
        assert "Journal of Tides" in here.text
        assert "After 12 months · Institutional Repository and 1 more" in here.text
        assert "At once · Preprint Repository" in here.text
        await here.point("#form", "Accepted version")
        assert "CC BY-NC" in here.text and "Rules for authors" in here.text
        await here.point("#form", "Ask again")
        await here.press("enter")
        assert not here.notices and "Journal of Tides" in here.text


async def test_your_own_account(terminal, admin):
    community = admin.create_community({"dc.title": "Watched"})
    person = admin.create_eperson("zuri@example.org", "Zuri", "Tester")
    admin.change_password(person, "Reader-password-1")
    try:
        async with terminal(SERVER) as here:
            await log_in(here, "zuri@example.org", "Reader-password-1")
            await here.press("3")
            here.app.screen.start(here.app.screen.watch_it(community))
            await here.settle()
            await fill_boxes(here, WEEKLY=True)
            here.app.open_account()
            await here.settle()
            assert "Every week" in here.text and "Watched" in here.text
            await here.point("#form", "First name")
            await here.press("enter")
            await fill_boxes(here, first="Zuriel", phone="555", language="pt-BR")
            assert "● Zuriel Tester" in here.text and "Português do Brasil" in here.text
            await here.press("p")
            await fill_boxes(here, current="wrong", new="Another-password-1", again="Another-password-1")
            assert "The current password is another one" in here.text
            await fill_boxes(here, current="Reader-password-1")
            assert "You have a new password." in here.notices
            # The login goes on
            await here.point("#form", "User agreement")
            await here.press("enter", "up", "enter")
            assert "Accepted" in here.text and "Not accepted" not in here.text
            await here.point("#form", "Watched")
            await here.press("delete", "enter")
            assert "Every week" not in here.text
        with DSpaceClient(SERVER) as client:
            client.login("zuri@example.org", "Another-password-1")
            person = client.get_current_user()
            assert "Zuriel" in person.name
            assert person.metadata["dspace.agreements.end-user"][0].value == "true"
    finally:
        admin.delete_eperson(person)
        admin.delete_community(community)


async def test_asks_for_a_copy_and_writes_to_the_repository(terminal, admin, studies):
    item = admin.create_item({"dc.title": "Closed tides"}, studies[None])
    file = admin.upload_bitstream(admin.create_bundle(item), b"words", name="closed.txt")
    for policy in admin.get_resource_policies(file).objects:
        admin.delete_resource_policy(policy)
    async with terminal(SERVER) as here:
        here.app.open_item(item)
        await here.settle()
        assert "Enter asks for a copy" in here.text
        await here.press("enter")
        await fill_boxes(here, name="Ann", email="ann@example.org")
        assert here.notices == ["The request is on its way. The answer comes by email."]
        await here.press("escape", "i")
        await here.point("OptionList", "Write to the repository")
        await here.press("enter")
        here.app.screen.query_one("TextArea").text = "Hello"
        await fill_boxes(here, email="ann@example.org")
        assert "Your message is on its way." in here.notices


async def test_comes_back_to_what_was_kept(terminal, admin, studies):
    item = admin.create_item({"dc.title": "Night reefs", "dc.subject": "Reefs"}, studies[None])

    async def keep(here) -> None:
        await here.press("asterisk", "enter")
        assert here.notices[-1] == "It is in your bookmarks."

    async def come_back(here, name: str) -> None:
        await here.press("B")
        await here.point("BookmarkList", name)
        await here.press("enter")

    async with terminal(SERVER) as here:
        here.app.open_item(item)
        await here.settle()
        await keep(here)
        here.app.open_object(studies[None])
        await here.settle()
        await keep(here)
        await here.press("f")
        await here.type("night")
        await here.press("enter")
        await here.point("#filters", "Reefs")
        await here.press("enter", "escape")
        await keep(here)
    # Another day
    async with terminal(SERVER) as here:
        await come_back(here, "Everything else")
        assert here.app.screen.current.uuid == studies[None].uuid
        await come_back(here, "night · ")
        assert "Night reefs" in here.text and "1-1 of 1" in here.text
        await here.press("1")
        await come_back(here, "Night reefs")
        assert here.app.screen.item.uuid == item.uuid
        admin.delete_item(item)
        await here.press("escape")
        await come_back(here, "Night reefs")
        assert "The repository doesn't have it any more." in here.text
        await here.press("enter", "B")
        assert "Everything else" in here.text
