"""Choosing a server."""

from time import monotonic
from typing import Any

from textual.app import ComposeResult
from textual.binding import Binding
from textual.color import Color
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
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.motion import FRAME
from dspace_tui.motion import Status
from dspace_tui.motion import gradient
from dspace_tui.motion import lit
from dspace_tui.motion import moves

# Shown until the person has servers of their own
EXAMPLE = {"https://demo.dspace.org/server": "DSpace demo site"}


class ServersScreen(Screen[None]):
    """The servers that were used before, and a place to type another one."""

    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("e", "rename", "Rename"),
        Binding("delete", "forget", "Forget"),
        Binding("ctrl+q", "app.quit", "Quit"),
    ]

    def __init__(self, address: str | None = None):
        super().__init__()
        # Where to connect right away
        self.address = address

    LOGO = "d s p a c e - t u i"

    def compose(self) -> ComposeResult:
        with Vertical(id="servers"):
            yield Static(self.LOGO, id="logo")
            yield Input(placeholder="demo.dspace.org", id="address", classes="box")
            yield OptionList(id="known", classes="box", markup=False)
            yield Status(id="connecting")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#address").border_title = "Address of a DSpace site"
        self.query_one("#known").border_title = "Servers"
        self.shining = self.set_interval(FRAME, self.shine, pause=True)
        self.show_known()
        if self.address:
            self.query_one("#address", Input).value = self.address
            self.open(self.address)
        elif self.app.settings.servers:
            self.query_one("#known").focus()

    def shine(self) -> None:
        """A light passes over the name of the app while it connects."""
        colors = self.app.theme_variables
        light = monotonic() * 22 % (len(self.LOGO) + 14)
        logo = lit(self.LOGO, light, 12, Color.parse(colors["accent"]), gradient(self))
        self.query_one("#logo", Static).update(logo)

    @property
    def known(self) -> dict[str, str]:
        return {one: self.app.settings.name_of(one) for one in self.app.settings.servers} or EXAMPLE

    @property
    def chosen(self) -> str | None:
        """The address with the cursor, when it is one of the person and not the example."""
        known = self.query_one("#known", OptionList)
        if not self.app.settings.servers or not known.has_focus or known.highlighted is None:
            return None
        return list(self.known)[known.highlighted]

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return bool(self.query("#known")) and self.chosen is not None if action in ("rename", "forget") else True

    def line(self, address: str, name: str) -> Content:
        many = len(self.app.settings.of(address))
        kept = f" · {many:,} bookmark{'' if many == 1 else 's'}" if many else ""
        about = f"{objects.one_line(address)}{kept}"
        return Content.assemble((objects.one_line(name), "bold"), "\n", (about, "$foreground 60%"))

    def show_known(self) -> None:
        known = self.query_one("#known", OptionList)
        place = known.highlighted or 0
        known.set_options(self.line(address, name) for address, name in self.known.items())
        known.highlighted = min(place, known.option_count - 1)
        self.refresh_bindings()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.open(event.value)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.open(list(self.known)[event.option_index])

    def open(self, address: str) -> None:
        self.run_worker(self.connect(address), exclusive=True)

    async def connect(self, address: str) -> None:
        message = self.query_one("#connecting", Status)
        message.wait(f"Connecting to {objects.one_line(address)}…")
        if moves(self):
            self.shining.resume()
        try:
            client, address = await connect(address)
        except ServerProblem as problem:
            self.shining.pause()
            self.query_one("#logo", Static).update(self.LOGO)
            message.say(objects.clean(str(problem)), "$text-error")
            return
        # A worker of the app, because this screen goes away before it ends
        self.app.run_worker(self.app.use(client, address))

    def action_forget(self) -> None:
        address, settings = self.chosen, self.app.settings

        def forget(sure: bool | None = True) -> None:
            if sure:
                settings.forget(address)
                self.show_known()

        if many := len(settings.of(address)):
            text = f"{settings.name_of(address)}\n\nIts bookmarks go too ({many:,})."
            self.app.push_screen(Question("Forget this server", text, "Forget it", loses_something=True), forget)
        else:
            forget()

    def action_rename(self) -> None:
        address, settings = self.chosen, self.app.settings

        async def save(new: dict[str, Any]) -> None:
            if not settings.rename(address, new["name"]):
                raise ServerProblem(f"The file could not be written: {settings.path()}")

        def renamed(done: bool | None) -> None:
            if done:
                self.show_known()
                self.app.renamed += 1

        own = settings.servers[address]
        form = Form(
            "Name of the server",
            {"name": Box("Name", settings.name_of(address), hint=objects.one_line(own))},
            save,
            hint="Only you see it. Without one, the server has its own name again.",
        )
        self.app.push_screen(form, renamed)

    def action_back(self) -> None:
        # There is nothing to go back to before the first server
        if self.app.client:
            self.dismiss()
