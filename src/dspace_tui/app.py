"""The app itself: the server that is open, and going from a screen to another."""

import asyncio
import shutil
import tempfile
from collections.abc import Awaitable
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from dataclasses import replace
from pathlib import Path
from typing import Any
from typing import TypeVar

from dspace import AsyncDSpaceClient
from dspace import DSpaceBitstream
from dspace import DSpaceEPerson
from dspace import DSpaceObject
from dspace import SearchFilter
from textual.app import App
from textual.binding import Binding
from textual.reactive import reactive
from textual.signal import Signal
from textual.theme import Theme
from textual.widget import Widget

from dspace_tui import bookmarks
from dspace_tui import objects
from dspace_tui.account import AccountScreen
from dspace_tui.account import LoginScreen
from dspace_tui.admin import AdminScreen
from dspace_tui.bookmarks import BookmarksScreen
from dspace_tui.checkup import Checkup
from dspace_tui.communities import CommunitiesScreen
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import LoginNeeded
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import Threads
from dspace_tui.connection import ask
from dspace_tui.connection import open_client
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.entities import find_linked
from dspace_tui.finding import find
from dspace_tui.home import HomeScreen
from dspace_tui.item import ItemScreen
from dspace_tui.item import downloads_folder
from dspace_tui.item import free_path
from dspace_tui.me import MeScreen
from dspace_tui.mine import MyDSpaceScreen
from dspace_tui.motion import Skeleton
from dspace_tui.people import PersonScreen
from dspace_tui.people import choose_person
from dspace_tui.profile import ProfileScreen
from dspace_tui.review import ReviewScreen
from dspace_tui.search import SearchScreen
from dspace_tui.servers import ServersScreen
from dspace_tui.session import Session
from dspace_tui.session import read_session
from dspace_tui.settings import DEFAULT_THEME
from dspace_tui.settings import Bookmark
from dspace_tui.settings import Settings
from dspace_tui.submission import Submission
from dspace_tui.submission import SubmissionScreen
from dspace_tui.waiting import can_act_as
from dspace_tui.widgets import ServerScreen

T = TypeVar("T")

THEME = Theme(
    name=DEFAULT_THEME,
    primary="#9ccc4c",
    secondary="#3fa7c4",
    accent="#f2b84b",
    warning="#f2b84b",
    error="#e5636a",
    success="#9ccc4c",
    foreground="#d5dce4",
    background="#0d1218",
    surface="#121921",
    panel="#1d2732",
    dark=True,
)
TABS = {
    "home": HomeScreen,
    "search": SearchScreen,
    "communities": CommunitiesScreen,
    "mine": MyDSpaceScreen,
    "admin": AdminScreen,
}


@dataclass
class Download:
    """A file on its way."""

    # A folder of its own, which is deleted at the end
    place: Path
    done: int = 0

    def show_progress(self, done: int, size: int | None) -> None:
        self.done = done


class DSpaceTui(App[None]):
    """Explore and manage a DSpace repository."""

    TITLE = "dspace-tui"
    CSS_PATH = "styles.tcss"
    BINDINGS = [Binding("ctrl+b", "stop_acting", "Back to you", priority=True)]
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (110, "-wide")]
    VERTICAL_BREAKPOINTS = [(0, "-short"), (32, "-tall")]

    # How many answers of the server are on their way
    asking: reactive[int] = reactive(0)
    # How many times the person changed their name, which is at the top of every screen
    renamed: reactive[int] = reactive(0)

    def __init__(self, server: str | None = None):
        super().__init__()
        self.server = server
        self.client: AsyncDSpaceClient | None = None
        self.address = ""
        self.session: Session | None = None
        # The login of the person at the keyboard, while the session is the one of someone else, and who that is
        self.myself: Session | None = None
        self.acted: DSpaceEPerson | None = None
        # Someone logged in or out, or the login ran out
        self.session_changed: Signal[Session | None] = Signal(self, "session_changed")
        self.settings = Settings.load()
        # How many servers were opened, and the mode of each tab
        self.opened = 0
        self.tabs: dict[str, str] = {}
        # Whose submissions are in the tab for them
        self.owner: str | None = None
        # The files that are being downloaded
        self.downloads: dict[str, Download] = {}
        # What was found in the metadata until now
        self.checkup: Checkup | None = None
        # The first item with a thumbnail that can't be shown, where it says how to see it
        self.item_without_picture = ""
        # What is being changed on the server
        self.changes: set[asyncio.Task] = set()
        self.register_theme(THEME)

    def on_mount(self) -> None:
        asyncio.get_running_loop().set_default_executor(Threads())
        self.theme = self.settings.theme if self.settings.theme in self.available_themes else DEFAULT_THEME
        self.theme_changed_signal.subscribe(self, self.remember_theme)
        self.push_screen(ServersScreen(self.server))
        if self.settings.had_mistake:
            text = f"What could be read is here. The file as it was is now {self.settings.copy_path()}"
            self.notify(text, title="The settings file has a mistake", severity="warning", timeout=15, markup=False)

    async def on_unmount(self) -> None:
        for download in self.downloads.values():
            shutil.rmtree(download.place, ignore_errors=True)
        if self.client:
            await self.client.close()

    def remember_theme(self, theme: Theme) -> None:
        if theme.name != self.settings.theme:
            self.settings.theme = theme.name
            self.settings.save()

    async def use(self, client: AsyncDSpaceClient, address: str) -> None:
        """Open a server, and forget what the screens showed of the one before."""
        old_client = self.client
        self.client, self.address, self.session, self.myself, self.owner = client, address, None, None, None
        self.settings.remember(address, client.api_info.dspaceName)
        await self.renew()
        if old_client:
            await old_client.close()

    async def renew(self, tab: str = "home") -> None:
        """Start again with new screens."""
        old_tabs = self.tabs
        # The names of the modes can't repeat
        self.opened += 1
        self.tabs = {name: f"{name}-{self.opened}" for name in TABS}
        for name, mode in self.tabs.items():
            self.add_mode(mode, TABS[name])
        await self.switch_mode(self.tabs[tab])
        for mode in old_tabs.values():
            await self.remove_mode(mode)

    async def act_as(self, person: DSpaceEPerson) -> None:
        """Use everything as someone else, as the server lets some administrators do."""
        client, myself = self.client, self.myself or self.session

        async def start() -> Session:
            if not await can_act_as(client, person, myself.user):
                raise ServerProblem(
                    "The server doesn't let you act as this person. Nobody can act as an administrator."
                )
            async with client.acting_as(person):
                return await read_session(client)

        session = await self.ask(start)
        self.myself, self.acted = myself, person
        await self.become(session)

    async def become(self, session: Session, tab: str = "home") -> None:
        # What the screens were still asking belongs to who they were for. A change or a download goes on as it started
        for worker in self.workers:
            if worker.node is not self:
                worker.cancel()
        self.session, self.owner, self.checkup = session, session.user, None
        self.tell_client()
        await self.renew(tab)

    def tell_client(self) -> None:
        """Who only administers a part of the site can have values hidden from them, so changes need more care."""
        self.client.sees_all_levels = self.session is not None and "administratorOf" in self.session.may

    def choose_person(self) -> None:
        choose_person(self)

    def action_stop_acting(self) -> None:
        self.run_worker(self.stop_acting(), group="acting", exclusive=True)

    async def stop_acting(self) -> None:
        """Go back to be who is at the keyboard, in the page of the person."""
        if myself := self.myself:
            self.myself = None
            await self.become(myself, "admin")
            self.push_screen(PersonScreen(self.acted, "admin"))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.myself is not None if action == "stop_acting" else super().check_action(action, parameters)

    @property
    def tab(self) -> str:
        """The tab that is open."""
        return self.current_mode.partition("-")[0]

    def action_go(self, tab: str) -> None:
        if tab == "mine" and self.session is None:
            self.push_screen(LoginScreen())
        elif tab != "admin" or (self.session and self.session.is_administrator):
            self.switch_mode(self.tabs[tab])

    async def ask(self, function: Callable[..., Awaitable[T]], *args: Any, **kwargs: Any) -> T:
        """Call a method of dspace-client. A login that ran out is noticed here.

        It stops when the person goes somewhere else, so what changes something goes in ``change`` instead.
        """
        answer = await self.answer(function, *args, **kwargs)
        if not self.is_running:
            # The app is closing. Its widgets go away before the requests are cancelled, so there is nowhere to show it
            raise asyncio.CancelledError
        return answer

    async def answer(self, function: Callable[..., Awaitable[T]], *args: Any, **kwargs: Any) -> T:
        """What a method of dspace-client answers, whatever the person does meanwhile."""
        session, client = self.session, self.client
        self.asking += 1
        try:
            if self.myself is None:
                return await ask(function, *args, **kwargs)
            async with client.acting_as(session.user):
                return await ask(function, *args, **kwargs)
        except LoginNeeded as problem:
            if session is None:
                raise
            if session is self.session:
                # Everything goes on without the login, instead of failing until there is another
                self.session = self.myself = None
                self.notify("Your login ran out. Press l to log in again.", severity="warning")
                self.run_worker(self.log_out(everywhere=False))
            raise LoginEnded("Your login ran out.") from problem
        finally:
            self.asking -= 1

    def get_loading_widget(self) -> Widget:
        return Skeleton()

    async def change(self, function: Callable[..., Awaitable[T]], *args: Any, **kwargs: Any) -> T:
        """The same for what changes something, which goes on to its end wherever the person goes."""
        work = asyncio.create_task(self.answer(function, *args, **kwargs))
        # The loop only keeps a weak reference
        self.changes.add(work)
        work.add_done_callback(self.changes.discard)
        try:
            return await asyncio.shield(work)
        except asyncio.CancelledError:
            # Nobody else would say what went wrong
            work.add_done_callback(self.tell_problem)
            raise

    def tell_problem(self, work: asyncio.Task) -> None:
        if not work.cancelled() and (problem := work.exception()):
            self.notify(str(problem), title="Not done", severity="error", markup=False)

    async def log_in(self, how: Callable[[AsyncDSpaceClient], Awaitable[None]]) -> None:
        """Log in with a method of the client that it gets.

        It is a new client, so that nothing changes if the login fails or is given up.
        """

        async def start() -> tuple[AsyncDSpaceClient, Session | None]:
            client = await open_client(self.address)
            try:
                await how(client)
                return client, await read_session(client)
            except BaseException:
                await client.close()
                raise

        await self.change_session(*await ask(start))

    async def log_out(self, everywhere: bool) -> None:
        """Go on without a login. Everywhere also ends the other sessions of the user, which is how DSpace does it."""
        if everywhere:
            await self.change(self.client.logout)
        await self.change_session(await ask(open_client, self.address), None)

    async def change_session(self, client: AsyncDSpaceClient, session: Session | None) -> None:
        old, self.client, self.session, self.myself = self.client, client, session, None
        self.tell_client()
        self.checkup = None
        self.session_changed.publish(session)
        await old.close()

    async def settle(self) -> None:
        """After a login or a logout that the person asked for, forget the submissions of who was there before.

        When a login only ran out, they stay on the screen, and go on after the next login of the same person.
        """
        user = self.session.user if self.session else None
        if self.tab == "admin" and not (self.session and self.session.is_administrator):
            await self.switch_mode(self.tabs["home"])
        if user == self.owner:
            return
        was_open, had_owner, old = self.tab == "mine", self.owner is not None, self.tabs["mine"]
        self.owner = user
        if not had_owner:
            return
        if was_open:
            await self.switch_mode(self.tabs["home"])
        self.opened += 1
        self.tabs["mine"] = f"mine-{self.opened}"
        self.add_mode(self.tabs["mine"], MyDSpaceScreen)
        await self.remove_mode(old)
        if was_open and user:
            await self.switch_mode(self.tabs["mine"])

    def action_account(self) -> None:
        self.push_screen(AccountScreen() if self.session else LoginScreen())

    def action_servers(self) -> None:
        self.push_screen(ServersScreen())

    async def action_find(self) -> None:
        screen = await self.search_screen()
        screen.query_one("#query").focus()

    async def search_screen(self) -> SearchScreen:
        """Go to the search, whatever is open there."""
        await self.switch_mode(self.tabs["search"])
        while type(self.screen) is not SearchScreen:
            await self.pop_screen()
        return self.screen

    def find_with(self, search_filter: SearchFilter, label: str) -> None:
        self.run_worker(self._find(search_filter=search_filter, label=label))

    def find_words(self, words: str) -> None:
        self.run_worker(self._find(words=words))

    def find_in(self, container: DSpaceObject) -> None:
        self.run_worker(self._find(scope=container))

    async def _find(self, **what) -> None:
        (await self.search_screen()).find(**what)

    def open_account(self) -> None:
        self.push_screen(MeScreen(self.tab))

    async def read_name(self) -> None:
        """The person may have another name now."""
        with suppress(ServerProblem):
            person = await self.ask(self.client.get_eperson, self.session.user)
            self.session = replace(self.session, name=objects.one_line(person.name) or self.session.name)
            self.renamed += 1

    def open_profile(self) -> None:
        self.push_screen(ProfileScreen(self.tab))

    def action_follow(self, authority: str, item: str) -> None:
        """Open the item that a value in the metadata of another one leads to."""

        async def follow() -> None:
            try:
                self.open_item(await self.ask(find_linked, self.client, authority, item))
            except ServerProblem as problem:
                self.notify(str(problem), severity="error", markup=False)

        self.run_worker(follow(), group="follow", exclusive=True)

    def open_submission(self, submission: Submission, come_back: Callable[[Any], Any]) -> None:
        """Go on with something that is not in the repository yet."""
        if submission.type == "workspaceitem":
            self.push_screen(SubmissionScreen(submission), come_back)
        else:
            self.push_screen(ReviewScreen(submission, None, self.tab), come_back)

    def open_item(self, item: DSpaceObject) -> None:
        behind, screen = self.screen, ItemScreen(item, tab=self.tab)

        def come_back(_: None) -> None:
            if screen.changed and isinstance(behind, ServerScreen):
                behind.action_reload()

        self.push_screen(screen, come_back)

    def open_object(self, obj: DSpaceObject) -> None:
        """Open an item, or go to a community or collection in the tree."""
        if obj.type == "item":
            self.open_item(obj)
        else:
            self.run_worker(self.show_in_tree(obj), group="follow", exclusive=True)

    async def show_in_tree(self, obj: DSpaceObject) -> None:
        await self.switch_mode(self.tabs["communities"])
        while not isinstance(self.screen, CommunitiesScreen):
            await self.pop_screen()
        await self.screen.go_to(obj)

    def action_open_by(self) -> None:
        """Ask for the handle, the DOI or the uuid of something, and open it."""

        async def look(new: dict[str, Any]) -> DSpaceObject:
            return await find(self.client, new["name"])

        box = Box("Handle, DOI, uuid or address", hint="Such as 123456789/42 or 10.1234/abc", required=True)
        form = Form("Go to", {"name": box}, look)
        form.DOING = "Looking for it…"
        self.push_screen(form, lambda done: self.open_object(form.saved) if done else None)

    def action_bookmark(self) -> None:
        """Keep what is on the screen, to come back to it another day."""
        if isinstance(self.screen, ServerScreen) and (bookmark := self.screen.bookmark()):
            bookmarks.keep(self, bookmark)
        else:
            self.notify("Open an item, a community, a collection, a search or a list from A to Z to bookmark it.")

    def action_bookmarks(self) -> None:
        def go(bookmark: Bookmark | None) -> None:
            if bookmark:
                self.run_worker(bookmarks.come_back(self, bookmark), group="follow", exclusive=True)

        self.push_screen(BookmarksScreen(), go)

    def download(self, file: DSpaceBitstream) -> None:
        """Save a file. It goes on when the person leaves the item."""
        if file.uuid in self.downloads:
            return
        folder = downloads_folder()
        try:
            # Somewhere else until it is complete, so that nobody opens half of a file
            place = Path(tempfile.mkdtemp(prefix=".dspace-tui-", dir=folder))
        except OSError as problem:
            self.notify(str(problem), title="Not downloaded", severity="error", markup=False)
            return
        self.downloads[file.uuid] = Download(place)
        self.run_worker(self._download(file, folder))

    async def _download(self, file: DSpaceBitstream, folder: Path) -> None:
        download = self.downloads[file.uuid]
        try:
            partial = await self.ask(
                self.client.download_bitstream, file, download.place / "file", progress=download.show_progress
            )
            destination = free_path(folder, file.name or "")
            partial.rename(destination)
        except (ServerProblem, OSError) as problem:
            self.notify(str(problem), title="Not downloaded", severity="error", markup=False)
        else:
            self.notify(str(destination), title="Downloaded", markup=False)
        del self.downloads[file.uuid]
        shutil.rmtree(download.place, ignore_errors=True)
