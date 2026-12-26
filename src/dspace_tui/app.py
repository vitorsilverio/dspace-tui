"""The app itself. For now it connects to a server and says which one it is."""

from dspace import DSpaceClient
from textual.app import App
from textual.app import ComposeResult
from textual.containers import Center
from textual.containers import Middle
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Static

from dspace_tui.connection import ConnectionProblem
from dspace_tui.connection import connect
from dspace_tui.text import clean


class DSpaceTui(App[None]):
    """Explore and manage a DSpace repository."""

    TITLE = "dspace-tui"
    BINDINGS = [("q", "quit", "Quit"), ("r", "connect", "Connect again")]
    CSS = """
    #server {
        width: auto;
        max-width: 90%;
        height: auto;
        padding: 1 3;
        border: round $primary;
        border-title-color: $accent;
        text-align: center;
    }
    #server.problem { border: round $error; }
    """

    def __init__(self, server: str):
        super().__init__()
        self.server = server
        self.client: DSpaceClient | None = None

    def compose(self) -> ComposeResult:
        with Middle(), Center():
            yield Static(id="server")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#server").border_title = self.TITLE
        self.action_connect()

    def on_unmount(self) -> None:
        if self.client:
            self.client.close()

    def action_connect(self) -> None:
        self.run_worker(self._connect(), exclusive=True)

    async def _connect(self) -> None:
        box = self.query_one("#server", Static)
        box.remove_class("problem")
        box.update(Content(f"Connecting to {self.server}…"))
        try:
            client = await connect(self.server)
        except ConnectionProblem as problem:
            box.add_class("problem")
            box.update(Content(clean(str(problem))))
            return
        if self.client:
            self.client.close()
        self.client = client
        info = client.api_info
        box.update(
            Content.assemble(
                (clean(info.dspaceName), "bold $accent"),
                "\n",
                clean(info.dspaceVersion),
                "\n",
                (clean(info.dspaceServer), "$text-muted"),
            )
        )
