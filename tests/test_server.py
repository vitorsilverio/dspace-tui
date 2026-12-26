"""Checks on a disposable DSpace. The README says how to start it. Run with ``pytest -m server``."""

import os

import pytest
from dspace import DSpaceClient

pytestmark = pytest.mark.server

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
        reader = client.create_eperson("reader@example.org", "Rita", "Reader")
        client.change_password(reader, "Reader-password-1")
        yield
        client.delete_community(community)
        client.delete_eperson(reader)


async def test_recent_submissions(terminal):
    async with terminal(SERVER) as here:
        print(here.text)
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
        print(here.text)
        assert "1-20 of 22" in here.text
        filters = here.app.screen.query_one("#filters")
        filters.focus()
        filters.highlighted = next(
            index for index, chosen in enumerate(filters.messages) if "Zabala" in getattr(chosen, "label", "")
        )
        await here.press("enter")
        assert "1-11 of 11" in here.text
        await here.press("x", "s")
        print(here.text)
        assert "Sort by" in here.text
        await here.press("escape", "slash")
        await here.type(" 21")
        await here.press("enter", "enter")
        print(here.text)
        assert "zebra.txt" in here.text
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
        print(here.text)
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
        print(here.text)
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
        print(here.text)
        assert "Administer" not in here.text
        await here.press("down", "enter")
        assert "not logged in" in here.text
