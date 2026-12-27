"""Opens every screen on a disposable DSpace, as an administrator and as someone else. Run with ``pytest -m server``.

The web interface isn't there, so it also shows that the app does without it.
"""

import os
import re

import pytest
from dspace import DSpaceClient
from dspace.dspace_objects import EndpointGroup
from textual.widgets import OptionList

from dspace_tui.bookmarks import BookmarksScreen
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import FileChooser
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.settings import Bookmark

# In one process, because the tests share what is on the server
pytestmark = [pytest.mark.server, pytest.mark.xdist_group("server")]

SERVER = os.environ.get("DSPACE_SERVER", "http://localhost:8080/server")
PASSWORD = "Reader-password-1"

WRONG = re.compile(r"does not understand|answered 5\d\d|took too long|could not be reached", re.IGNORECASE)
# What ends the visit, leaves the terminal or changes something at once. The other keys open something, or ask first
LEFT_ALONE = {"back", "browser", "copy", "delete", "dismiss", "find", "leave", "move", "pause", "save", "send"}
AT_ONCE = re.compile(r"Hide|Show it|Give it a DOI|Put it back|Log out|Run|Export|Move it|Remove it|Open it first")


@pytest.fixture(scope="module")
def ordinary():
    """Content of each kind, and someone who sends submissions to one collection and reviews what comes in."""
    with DSpaceClient(SERVER) as admin:
        admin.login("admin@example.org", "admin")
        community = admin.create_community({"dc.title": "Every screen"})
        papers = admin.create_collection({"dc.title": "Papers"}, community)
        person = admin.create_eperson("olga@example.org", "Olga", "Ordinary")
        admin.change_password(person, PASSWORD)
        for role in (EndpointGroup.SUBMITTERS, EndpointGroup.WORKFLOW_EDITOR):
            admin.add_group_member(admin.create_collection_role(papers, role), person)
        fields = {"dc.title": "The last reef", "dc.contributor.author": "Reef, Rita", "dc.date.issued": "2026"}
        item = admin.create_item({**fields, "dc.subject": "Reefs"}, papers)
        admin.upload_bitstream(admin.create_bundle(item), b"reefs", name="reef.txt")
        with DSpaceClient(SERVER) as client:
            client.login(person.email, PASSWORD)
            for title in ("Unfinished", "In review"):
                fields = {"dc.title": title, "dc.date.issued": "2026", "dc.type": "Article"}
                submission = client.fill_submission(client.create_submission(papers), fields)
            submission = client.upload_submission_file(submission, b"words", "words.txt")
            client.submit(client.accept_submission_license(submission))
        yield item
        admin.delete_community(community)
        admin.delete_eperson(person)


class Visit:
    """Goes from screen to screen with the keys that each one shows, and comes back with Escape."""

    def __init__(self, here):
        self.here = here
        self.seen: dict[str, str] = {}
        self.tab = ""

    @property
    def app(self):
        return self.here.app

    def name(self) -> str:
        """The kind of the screen, with the titles of its boxes but not what comes from the server."""
        titles = [str(widget.border_title) for widget in self.app.screen.query("*") if widget.border_title]
        return " | ".join([type(self.app.screen).__name__, *(re.sub(r"[:·].*", "", title) for title in titles[:3])])

    def check(self, path: str) -> None:
        shown = "\n".join([self.here.text, *self.here.notices])
        assert not WRONG.search(shown), f"{path}\n{shown}"
        self.app.clear_notifications()

    async def start(self, tab: str) -> None:
        self.tab = tab
        self.app.action_go(tab)
        await self.here.settle()

    async def back_to(self, screen, path: str) -> None:
        for _ in range(8):
            if self.app.screen is screen:
                return
            if self.app.tab == self.tab:
                await self.here.press("escape")
            else:
                await self.start(self.tab)
        raise AssertionError(f"{path} doesn't go back to where it was opened from, but to {self.name()}")

    async def go(self, path: str) -> None:
        """Open what can be opened from this screen, unless it is a kind that was already seen."""
        self.check(path)
        screen, name = self.app.screen, self.name()
        if name in self.seen:
            return
        self.seen[name] = path
        if isinstance(screen, Choice | Editor | FileChooser | Finder | Question):
            return
        for key, active in list(screen.active_bindings.items()):
            action = active.binding.action
            # The keys of a list only move its cursor, and the ones of the app are the same everywhere
            if action.startswith("app."):
                opens = action in ("app.open_by", "app.bookmarks") and path == "home"
            else:
                # A bookmark takes the place of the list, and test_bookmarks.py opens each kind
                chooses = action == "select" and not isinstance(screen, BookmarksScreen)
                opens = chooses or (active.node is screen and action.partition("(")[0] not in LEFT_ALONE)
            if active.enabled and opens:
                await self.open(screen, key, f"{path} > {key}")

    async def open(self, screen, key: str, path: str) -> None:
        await self.back_to(screen, path)
        await self.here.press(key)
        opened = self.app.screen
        if opened is screen:
            self.check(path)
            return
        new = self.name() not in self.seen
        await self.go(path)
        if new and isinstance(opened, Choice):
            options = opened.query_one(OptionList)
            for index, option in enumerate([str(option.prompt).strip("● ") for option in options.options]):
                if not AT_ONCE.match(option):
                    await self.choose(screen, key, index, f"{path} > {option}")
        await self.back_to(screen, path)

    async def choose(self, screen, key: str, index: int, path: str) -> None:
        # A choice closes when something is chosen
        await self.back_to(screen, path)
        await self.here.press(key)
        self.app.screen.query_one(OptionList).highlighted = index
        await self.here.press("enter")
        if self.app.screen is screen:
            self.check(path)
        else:
            await self.go(path)

    async def everything(self, item) -> None:
        self.app.settings.keep(self.app.address, Bookmark("Kept", "item", {"id": item.uuid}))
        for tab in ("home", "search", "communities", "mine"):
            await self.start(tab)
            await self.go(tab)
        self.app.open_item(item)
        await self.here.settle()
        await self.go("item")
        await self.start("admin")
        if self.app.tab == "admin":
            await self.administration()

    async def administration(self) -> None:
        screen = self.app.screen
        sections = screen.query_one("#sections", OptionList)
        for index, section in enumerate(sections.options):
            if section.disabled:
                continue
            await self.back_to(screen, str(section.prompt))
            sections.highlighted = index
            await self.here.settle()
            screen.query_one("#records").focus()
            await self.here.settle()
            self.seen.pop(self.name(), None)
            await self.go(f"admin > {section.prompt}")
        await self.back_to(screen, "admin")


async def visit(here, item) -> dict[str, str]:
    going = Visit(here)
    await going.everything(item)
    print(*(f"{path}: {name}" for name, path in going.seen.items()), sep="\n")
    return going.seen


async def log_in(here, user: str, password: str) -> None:
    await here.app.log_in(lambda client: client.login(user, password))
    await here.app.settle()
    await here.settle()


async def test_an_administrator(terminal, ordinary):
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        seen = await visit(here, ordinary)
    assert len(seen) > 90


async def test_without_a_login(terminal, ordinary):
    async with terminal(SERVER) as here:
        seen = await visit(here, ordinary)
    assert not any(name.startswith(("AdminScreen", "MyDSpaceScreen")) for name in seen)


async def test_someone_else(terminal, ordinary):
    async with terminal(SERVER) as here:
        await log_in(here, "olga@example.org", PASSWORD)
        seen = await visit(here, ordinary)
    async with terminal(SERVER) as here:
        await log_in(here, "admin@example.org", "admin")
        person = await here.app.ask(here.app.client.find_eperson_by_email, "olga@example.org")
        await here.app.act_as(person)
        await here.settle()
        # Acting as them shows what they see, nothing more and nothing less
        assert set(await visit(here, ordinary)) == set(seen)
