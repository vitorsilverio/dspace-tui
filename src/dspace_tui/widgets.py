"""The parts that the screens have in common."""

import webbrowser
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Sequence
from typing import Any
from typing import TypeVar

from dspace import DSpaceClient
from dspace import DSpaceObject
from dspace import Facet
from dspace import FacetValue
from dspace import SearchFilter
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.color import Color
from textual.color import Gradient
from textual.containers import Horizontal
from textual.content import Content
from textual.message import Message
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import OptionList
from textual.widgets import Static
from textual.widgets.option_list import Option

from dspace_tui import objects
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import ServerProblem
from dspace_tui.session import Session

T = TypeVar("T")

# For the screens with many keys of their own. These work there too, but the footer has no room for them
QUIET = [
    Binding("slash", "app.find", "Search", show=False),
    Binding("r", "reload", "Reload", show=False),
    Binding("l", "app.account", "Account", show=False),
    Binding("c", "app.servers", "Servers", show=False),
]


class ServerScreen(Screen[None]):
    """A screen that shows what is on the server."""

    BINDINGS = [
        Binding("1", "app.go('home')", "Home", show=False),
        Binding("2", "app.go('search')", "Search", show=False),
        Binding("3", "app.go('communities')", "Communities", show=False),
        Binding("4", "app.go('mine')", "My DSpace", show=False),
        Binding("slash", "app.find", "Search"),
        Binding("r", "reload", "Reload"),
        Binding("l", "app.account", "Account"),
        Binding("c", "app.servers", "Servers"),
        Binding("q", "app.quit", "Quit"),
    ]

    @property
    def client(self) -> DSpaceClient:
        return self.app.client

    def on_mount(self) -> None:
        # What people see depends on who they are
        self.app.session_changed.subscribe(self, self.show_session)

    def show_session(self, session: Session | None) -> None:
        self.query_one(TopBar).show()
        self.action_reload()

    def action_reload(self) -> None:
        """Ask the server again."""

    async def fill(self, widget: Widget, function: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
        """Ask the server for what goes in a widget, which says that it is loading.

        A problem is shown in the widget, and the answer is None.
        """
        # A widget that is loading loses the cursor
        had_focus = widget.has_focus or (widget.loading and self.focused is None)
        widget.loading = True
        answer, problem = None, None
        # If another request took the place of this one, or the screen was closed, nothing below runs
        try:
            answer = await self.app.ask(function, *args, **kwargs)
        except LoginEnded:
            # The app says it once, and then every screen loads again
            pass
        except ServerProblem as raised:
            problem = str(raised)
        widget.loading = False
        if problem and hasattr(widget, "show_problem"):
            widget.show_problem(problem)
        elif problem:
            self.notify(problem, severity="error", markup=False)
        if had_focus and self.focused is None:
            widget.focus()
        # The keys of the widget were off while it was loading
        self.refresh_bindings()
        return answer

    def start(self, work: Awaitable[None], group: str = "load") -> None:
        """Do something that asks the server, instead of what the same group was still doing."""
        self.run_worker(work, group=group, exclusive=True)

    def open_in_browser(self, obj: DSpaceObject) -> None:
        address = objects.web_address(self.client.api_info.dspaceUI, obj)
        if address is None:
            self.notify("The server doesn't say where the page of this is.", severity="warning")
            return
        # On a server without a browser nothing opens, so the address is there to copy
        opened = webbrowser.open(address)
        self.notify(address, title="Opened in the browser" if opened else "Its page", markup=False)


class Tab(Static):
    """The name of a tab, to click on."""

    def __init__(self, tab: str, label: str, is_open: bool):
        super().__init__(label, classes="open" if is_open else None)
        self.tab = tab

    def on_click(self) -> None:
        self.app.action_go(self.tab)


class TopBar(Horizontal):
    """The name of the app, the tabs and the server."""

    TABS = {"home": "1 Home", "search": "2 Search", "communities": "3 Communities", "mine": "4 My DSpace"}

    def __init__(self, tab: str):
        super().__init__()
        self.tab = tab

    def compose(self) -> ComposeResult:
        yield Static("dspace-tui", id="name")
        for tab, label in self.TABS.items():
            yield Tab(tab, label, tab == self.tab)
        yield Static(id="server-name")
        yield Static(id="user")

    def on_mount(self) -> None:
        self.show()

    def show(self) -> None:
        """Say which server it is and who is logged in."""
        info, session = self.app.client.api_info, self.app.session
        for tab in self.query(Tab):
            tab.display = tab.tab != "mine" or session is not None or self.tab == "mine"
        self.query_one("#server-name", Static).update(
            Content.assemble(
                (objects.one_line(info.dspaceName), "bold"),
                (f"  {objects.one_line(info.dspaceVersion)}", "$foreground 60%"),
            )
        )
        name = Content.styled(f"● {session.name}", "$text-success") if session else Content("not logged in")
        self.query_one("#user", Static).update(name)


class ServerList(OptionList):
    """A list of what a server has, or a sentence when there is nothing to list."""

    BINDINGS = [
        Binding("j", "cursor_down", show=False),
        Binding("k", "cursor_up", show=False),
    ]

    def __init__(self, **kwargs: Any):
        super().__init__(markup=False, **kwargs)
        self.sentence: tuple[str, str] | None = None

    @property
    def room(self) -> int:
        """How many characters fit in a line."""
        return max(self.scrollable_content_region.width - 2, 20)

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        """Show a sentence in the place of the list."""
        self.sentence = (text, style)
        self.draw_sentence()

    def show_problem(self, text: str) -> None:
        self.border_subtitle = ""
        self.say(f"{text}\n\nPress r to try again.", "$text-error")

    def draw_sentence(self) -> None:
        lines = Content.styled(*self.sentence).wrap(self.room)
        self.set_options([Option(Content("\n").join(lines), disabled=True)])

    def draw(self) -> None:
        """Write the list again, in the room that there is now."""

    def on_resize(self, event: events.Resize) -> None:
        if self.sentence:
            self.draw_sentence()
            return
        highlighted = self.highlighted
        self.draw()
        self.highlighted = highlighted


class ResultList(ServerList):
    """Items, two lines each, and which page of them this is."""

    BINDINGS = [
        Binding("enter", "select", "Open"),
        Binding("n,right", "turn(1)", "Next"),
        Binding("p,left", "turn(-1)", "Previous"),
    ]

    class PageTurned(Message):
        """The person asked for another page."""

        def __init__(self, page: int):
            super().__init__()
            self.page = page

    class ItemHighlighted(Message):
        """The cursor is on another item, or on none."""

        def __init__(self, item: DSpaceObject | None):
            super().__init__()
            self.item = item

    class ItemChosen(Message):
        """The person wants to open an item."""

        def __init__(self, item: DSpaceObject):
            super().__init__()
            self.item = item

    def __init__(self, date: Callable[[DSpaceObject], str] = objects.added, **kwargs: Any):
        super().__init__(**kwargs)
        self.items: Sequence[DSpaceObject] = []
        self.page = 0
        self.pages = 0
        # Which date is at the right side
        self.date = date

    def show(self, items: Sequence[DSpaceObject], page: int, size: int, total: int, empty: str) -> None:
        self.items = items
        self.page = page
        self.pages = -(-total // size) if size else 0
        self.border_subtitle = f"{page * size + 1}-{page * size + len(items)} of {total:,}" if items else ""
        if not items:
            self.say(empty)
            return
        self.sentence = None
        self.draw()
        self.highlighted = 0

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        self.items = []
        super().say(text, style)
        self.post_message(self.ItemHighlighted(None))

    def draw(self) -> None:
        self.set_options([Option(self.two_lines(item, self.room)) for item in self.items])

    def two_lines(self, item: DSpaceObject, width: int) -> Content:
        date = self.date(item)
        name = Content.styled(objects.title(item), "bold").truncate(width - len(date) - 1, ellipsis=True, pad=True)
        about = " · ".join(part for part in ("; ".join(objects.authors(item)), objects.first(item, "dc.type")) if part)
        second = Content.styled(about or "No author", "$foreground 60%").truncate(width, ellipsis=True)
        return Content.assemble(name, " ", (date, "$text-secondary"), "\n", second)

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        event.stop()
        if self.items:
            self.post_message(self.ItemHighlighted(self.items[event.option_index]))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if self.items:
            self.post_message(self.ItemChosen(self.items[event.option_index]))

    def action_turn(self, pages: int) -> None:
        if 0 <= self.page + pages < self.pages:
            self.post_message(self.PageTurned(self.page + pages))


class FacetList(ServerList):
    """The values of one or more facets, each with a meter of how many items have it."""

    BINDINGS = [
        Binding("enter", "select", "Filter"),
    ]

    class Chosen(Message):
        """The person wants only the items with a value."""

        def __init__(self, facet: str, value: FacetValue):
            super().__init__()
            self.filter: SearchFilter = objects.facet_filter(facet, value)
            self.label = f"{objects.facet_name(facet)}: {objects.facet_label(facet, value.label)}"

    class MoreWanted(Message):
        """The person wants to see more values of a facet."""

        def __init__(self, facet: str):
            super().__init__()
            self.facet = facet

    class FilterRemoved(Message):
        """The person doesn't want one of the filters any more."""

        def __init__(self, index: int):
            super().__init__()
            self.index = index

    def __init__(self, headings: bool = True, **kwargs: Any):
        super().__init__(**kwargs)
        self.headings = headings
        self.facets: Sequence[Facet] = []
        self.filters: Sequence[str] = []
        self.messages: list[Message | None] = []

    def show(self, facets: Sequence[Facet], filters: Sequence[str] = ()) -> None:
        """Show the facets that have values, after the filters that are already on."""
        self.facets = [facet for facet in facets if facet.values]
        self.filters = filters
        if self.facets or filters:
            self.sentence = None
            self.draw()
        else:
            self.say("Nothing here yet")

    def draw(self) -> None:
        width = self.room
        options: list[Option] = []
        self.messages = []

        def add(prompt: Content, chosen: Message | None) -> None:
            options.append(Option(prompt, disabled=chosen is None))
            self.messages.append(chosen)

        if self.filters:
            add(Content.styled("Filters", "bold $text-accent"), None)
            for index, label in enumerate(self.filters):
                text = Content.assemble(("✕ ", "$text-error"), label).truncate(width, ellipsis=True)
                add(text, self.FilterRemoved(index))
        for facet in self.facets:
            if self.headings:
                space = "\n" if options else ""
                add(Content.styled(f"{space}{objects.facet_name(facet.name)}", "bold $text-accent"), None)
            most = max(value.count for value in facet.values)
            for value in facet.values:
                add(self.value_line(facet.name, value, most, width), self.Chosen(facet.name, value))
            if self.headings and "next" in (facet.links or {}):
                add(Content.styled("more…", "$foreground 60%"), self.MoreWanted(facet.name))
        self.set_options(options)

    def value_line(self, facet: str, value: FacetValue, most: int, width: int) -> Content:
        count = f"{value.count:,}".rjust(6)
        # The name matters more than the meter when there is little room
        squares = 8 if width >= 30 else 3
        label = Content(objects.facet_label(facet, value.label))
        label = label.truncate(max(width - squares - len(count) - 1, 5), ellipsis=True, pad=True)
        return Content.assemble(label, " ", meter(self, value.count / most, squares), (count, "$foreground 60%"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if chosen := self.messages[event.option_index]:
            self.post_message(chosen)


def gradient(widget: Widget) -> Gradient:
    """From one color of the theme to another, for everything that is a measure."""
    colors = widget.app.theme_variables
    return Gradient.from_colors(Color.parse(colors["secondary"]), Color.parse(colors["primary"]))


def meter(widget: Widget, part: float, width: int) -> Content:
    """A line of small squares, as in btop."""
    # Something is always there for what is more than zero
    filled = max(round(part * width), 1) if part > 0 else 0
    colors = gradient(widget)
    squares = [("■", colors.get_color(place / max(width - 1, 1)).hex) for place in range(filled)]
    return Content.assemble(*squares, ("■" * (width - filled), "$foreground 15%"))


class Columns(Static):
    """A chart with one column for each value."""

    EIGHTHS = " ▁▂▃▄▅▆▇█"

    def __init__(self, **kwargs: Any):
        super().__init__(markup=False, **kwargs)
        self.values: Sequence[tuple[str, int]] = []

    def show(self, values: Sequence[tuple[str, int]]) -> None:
        self.values = values
        self.draw()

    def show_problem(self, text: str) -> None:
        self.values = []
        self.update(Content.styled(text, "$text-error"))

    def on_resize(self) -> None:
        self.draw()

    def draw(self) -> None:
        width, height = self.content_size
        if not self.values or height < 3:
            return
        # The newest ones, when there is no room for all. Each column has its label under it
        room = max(len(label) for label, _ in self.values) + 2
        shown = self.values[-max(width // room, 1) :]
        room = min(width // len(shown), 14)
        most = max(count for _, count in shown) or 1
        tall = height - 2
        colors = gradient(self)
        lines = [Content("").join(Content.styled(f"{count:,}".center(room), "$foreground 60%") for _, count in shown)]
        for row in range(tall, 0, -1):
            color = colors.get_color((row - 1) / max(tall - 1, 1)).hex
            cells = (self.EIGHTHS[min(max(round(count / most * tall * 8) - (row - 1) * 8, 0), 8)] for _, count in shown)
            lines.append(Content.styled("".join((cell * (room - 2)).center(room) for cell in cells), color))
        lines.append(Content("".join(label.center(room) for label, _ in shown)))
        self.update(Content("\n").join(lines))
