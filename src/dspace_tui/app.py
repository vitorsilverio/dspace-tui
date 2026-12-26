"""The app itself: the server that is open, and going from a screen to another."""

from contextlib import suppress
from pathlib import Path

from dspace import DSpaceBitstream
from dspace import DSpaceClient
from dspace import DSpaceObject
from dspace import SearchFilter
from platformdirs import user_downloads_path
from textual.app import App
from textual.theme import Theme

from dspace_tui.communities import CommunitiesScreen
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import ask
from dspace_tui.home import HomeScreen
from dspace_tui.item import ItemScreen
from dspace_tui.item import free_path
from dspace_tui.search import SearchScreen
from dspace_tui.servers import ServersScreen
from dspace_tui.settings import DEFAULT_THEME
from dspace_tui.settings import Settings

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
TABS = {"home": HomeScreen, "search": SearchScreen, "communities": CommunitiesScreen}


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
        self.settings = Settings.load()
        # How many servers were opened, and the mode of each tab
        self.opened = 0
        self.tabs: dict[str, str] = {}
        # Where the content of each file is going, until it is complete
        self.downloads: dict[str, Path] = {}
        self.register_theme(THEME)

    def on_mount(self) -> None:
        self.theme = self.settings.theme if self.settings.theme in self.available_themes else DEFAULT_THEME
        self.theme_changed_signal.subscribe(self, self.remember_theme)
        self.push_screen(ServersScreen(self.server))

    def on_unmount(self) -> None:
        for partial in self.downloads.values():
            with suppress(OSError):
                partial.unlink()
        if self.client:
            self.client.close()

    def remember_theme(self, theme: Theme) -> None:
        if theme.name != self.settings.theme:
            self.settings.theme = theme.name
            self.settings.save()

    async def use(self, client: DSpaceClient, address: str) -> None:
        """Open a server, and forget what the screens showed of the one before."""
        old_client, old_tabs = self.client, self.tabs
        self.client = client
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
        self.switch_mode(self.tabs[tab])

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
        self.push_screen(ItemScreen(item, tab=self.tab))

    def download(self, file: DSpaceBitstream) -> None:
        """Save a file. It goes on when the person leaves the item."""
        if file.uuid not in self.downloads:
            folder = user_downloads_path()
            destination = free_path(folder if folder.is_dir() else Path.cwd(), file.name or "")
            # Under another name until it is complete, so that nobody opens half of a file
            self.downloads[file.uuid] = destination.with_name(f"{destination.name}.part")
            self.run_worker(self._download(file, destination))

    async def _download(self, file: DSpaceBitstream, destination: Path) -> None:
        partial = self.downloads[file.uuid]
        try:
            await ask(self.client.download_bitstream, file, partial)
            partial.rename(destination)
        except (ServerProblem, OSError) as problem:
            partial.unlink(missing_ok=True)
            self.notify(str(problem), title="Not downloaded", severity="error", markup=False)
        else:
            self.notify(str(destination), title="Downloaded", markup=False)
        del self.downloads[file.uuid]
