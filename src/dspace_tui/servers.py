"""Choosing a server."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.content import Content
from textual.screen import Screen
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import connect

# Shown until the person has servers of their own
EXAMPLE = {"https://demo.dspace.org/server": "DSpace demo site"}


class ServersScreen(Screen[None]):
    """The servers that were used before, and a place to type another one."""

    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("delete", "forget", "Forget"),
        Binding("ctrl+q", "app.quit", "Quit"),
    ]

    def __init__(self, address: str | None = None):
        super().__init__()
        # Where to connect right away
        self.address = address

    def compose(self) -> ComposeResult:
        with Vertical(id="servers"):
            yield Static("d s p a c e - t u i", id="logo")
            yield Input(placeholder="demo.dspace.org", id="address", classes="box")
            yield OptionList(id="known", classes="box", markup=False)
            yield Static(id="connecting", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#address").border_title = "Address of a DSpace site"
        self.query_one("#known").border_title = "Servers"
        self.show_known()
        if self.address:
            self.query_one("#address", Input).value = self.address
            self.open(self.address)
        elif self.app.settings.servers:
            self.query_one("#known").focus()

    @property
    def known(self) -> dict[str, str]:
        return self.app.settings.servers or EXAMPLE

    def show_known(self) -> None:
        known = self.query_one("#known", OptionList)
        known.set_options(
            Content.assemble((objects.one_line(name), "bold"), "\n", (objects.one_line(address), "$foreground 60%"))
            for address, name in self.known.items()
        )
        known.highlighted = 0

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.open(event.value)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.open(list(self.known)[event.option_index])

    def open(self, address: str) -> None:
        self.run_worker(self.connect(address), exclusive=True)

    async def connect(self, address: str) -> None:
        message = self.query_one("#connecting", Static)
        message.update(Content(f"Connecting to {objects.one_line(address)}…"))
        try:
            client, address = await connect(address)
        except ServerProblem as problem:
            message.update(Content.styled(objects.clean(str(problem)), "$text-error"))
            return
        # A worker of the app, because this screen goes away before it ends
        self.app.run_worker(self.app.use(client, address))

    def action_forget(self) -> None:
        known = self.query_one("#known", OptionList)
        if known.has_focus and known.highlighted is not None and self.app.settings.servers:
            self.app.settings.forget(list(self.known)[known.highlighted])
            self.show_known()

    def action_back(self) -> None:
        # There is nothing to go back to before the first server
        if self.app.client:
            self.dismiss()
