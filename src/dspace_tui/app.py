"""The app itself: the server that is open, and going from a screen to another."""

import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from typing import TypeVar

from dspace import DSpaceBitstream
from dspace import DSpaceClient
from dspace import DSpaceObject
from dspace import SearchFilter
from platformdirs import user_downloads_path
from textual.app import App
from textual.signal import Signal
from textual.theme import Theme

from dspace_tui.account import AccountScreen
from dspace_tui.account import LoginScreen
from dspace_tui.communities import CommunitiesScreen
from dspace_tui.connection import TIMEOUT
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import LoginNeeded
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import ask
from dspace_tui.home import HomeScreen
from dspace_tui.item import ItemScreen
from dspace_tui.item import free_path
from dspace_tui.mine import MyDSpaceScreen
from dspace_tui.search import SearchScreen
from dspace_tui.servers import ServersScreen
from dspace_tui.session import Session
from dspace_tui.session import read_session
from dspace_tui.settings import DEFAULT_THEME
from dspace_tui.settings import Settings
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
TABS = {"home": HomeScreen, "search": SearchScreen, "communities": CommunitiesScreen, "mine": MyDSpaceScreen}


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
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (110, "-wide")]
    VERTICAL_BREAKPOINTS = [(0, "-short"), (32, "-tall")]

    def __init__(self, server: str | None = None):
        super().__init__()
        self.server = server
        self.client: DSpaceClient | None = None
        self.address = ""
        self.session: Session | None = None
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
        self.register_theme(THEME)

    def on_mount(self) -> None:
        self.theme = self.settings.theme if self.settings.theme in self.available_themes else DEFAULT_THEME
        self.theme_changed_signal.subscribe(self, self.remember_theme)
        self.push_screen(ServersScreen(self.server))

    def on_unmount(self) -> None:
        for download in self.downloads.values():
            shutil.rmtree(download.place, ignore_errors=True)
        if self.client:
            self.client.close()

    def remember_theme(self, theme: Theme) -> None:
        if theme.name != self.settings.theme:
            self.settings.theme = theme.name
            self.settings.save()

    async def use(self, client: DSpaceClient, address: str) -> None:
        """Open a server, and forget what the screens showed of the one before."""
        old_client, old_tabs = self.client, self.tabs
        self.client, self.address, self.session, self.owner = client, address, None, None
        self.settings.remember(address, client.api_info.dspaceName)
        # Each server has its own screens, so the names of their modes can't repeat
        self.opened += 1
        self.tabs = {tab: f"{tab}-{self.opened}" for tab in TABS}
        for tab, mode in self.tabs.items():
            self.add_mode(mode, TABS[tab])
        await self.switch_mode(self.tabs["home"])
        for mode in old_tabs.values():
            await self.remove_mode(mode)
        if old_client:
            old_client.close()

    @property
    def tab(self) -> str:
        """The tab that is open."""
        return self.current_mode.partition("-")[0]

    def action_go(self, tab: str) -> None:
        if tab == "mine" and self.session is None:
            self.push_screen(LoginScreen())
        else:
            self.switch_mode(self.tabs[tab])

    async def ask(self, function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Call a method of dspace-client in the background. A login that ran out is noticed here."""
        session = self.session
        try:
            return await ask(function, *args, **kwargs)
        except LoginNeeded as problem:
            if session is None:
                raise
            if session is self.session:
                # Everything goes on without the login, instead of failing until there is another
                self.session = None
                self.notify("Your login ran out. Press l to log in again.", severity="warning")
                self.run_worker(self.log_out(everywhere=False))
            raise LoginEnded("Your login ran out.") from problem

    async def log_in(self, how: Callable[[DSpaceClient], None]) -> None:
        """Log in with a method of the client that it gets.

        It is a new client, so that nothing changes if the login fails or is given up.
        """
        address = self.address

        def start() -> tuple[DSpaceClient, Session | None]:
            client = DSpaceClient(address, timeout=TIMEOUT)
            try:
                how(client)
                return client, read_session(client)
            except BaseException:
                client.close()
                raise

        self.change_session(*await ask(start))

    async def log_out(self, everywhere: bool) -> None:
        """Go on without a login. Everywhere also ends the other sessions of the user, which is how DSpace does it."""
        if everywhere:
            await self.ask(self.client.logout)
        self.change_session(await ask(DSpaceClient, self.address, timeout=TIMEOUT), None)

    def change_session(self, client: DSpaceClient, session: Session | None) -> None:
        old, self.client, self.session = self.client, client, session
        self.session_changed.publish(session)
        old.close()

    async def settle(self) -> None:
        """After a login or a logout that the person asked for, forget the submissions of who was there before.

        When a login only ran out, they stay on the screen, and go on after the next login of the same person.
        """
        user = self.session.user if self.session else None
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
        while not isinstance(self.screen, SearchScreen):
            await self.pop_screen()
        return self.screen

    def find_with(self, search_filter: SearchFilter, label: str) -> None:
        self.run_worker(self._find(search_filter=search_filter, label=label))

    def find_in(self, container: DSpaceObject) -> None:
        self.run_worker(self._find(scope=container))

    async def _find(self, **what) -> None:
        (await self.search_screen()).find(**what)

    def open_item(self, item: DSpaceObject) -> None:
        behind, screen = self.screen, ItemScreen(item, tab=self.tab)

        def come_back(_: None) -> None:
            if screen.changed and isinstance(behind, ServerScreen):
                behind.action_reload()

        self.push_screen(screen, come_back)

    def download(self, file: DSpaceBitstream) -> None:
        """Save a file. It goes on when the person leaves the item."""
        if file.uuid in self.downloads:
            return
        folder = user_downloads_path()
        folder = folder if folder.is_dir() else Path.cwd()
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
