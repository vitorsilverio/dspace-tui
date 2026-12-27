"""The parts that the screens have in common."""

import webbrowser
from collections import Counter
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterator
from collections.abc import Sequence
from typing import Any
from typing import TypeVar

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace import Facet
from dspace import FacetValue
from dspace import SearchFilter
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.content import Content
from textual.message import Message
from textual.reactive import reactive
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import OptionList
from textual.widgets import Static
from textual.widgets.option_list import Option

from dspace_tui import objects
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import ServerProblem
from dspace_tui.motion import gradient
from dspace_tui.motion import meter
from dspace_tui.motion import moves
from dspace_tui.motion import refreshing
from dspace_tui.motion import spinner
from dspace_tui.session import Session
from dspace_tui.settings import Bookmark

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
        Binding("5", "app.go('admin')", "Administration", show=False),
        Binding("g", "app.open_by", "Go to", show=False),
        Binding("asterisk", "app.bookmark", "Bookmark", show=False, key_display="*"),
        Binding("B", "app.bookmarks", "Bookmarks", show=False),
        Binding("slash", "app.find", "Search"),
        Binding("r", "reload", "Reload"),
        Binding("l", "app.account", "Account"),
        Binding("c", "app.servers", "Servers"),
        Binding("q", "app.quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        # The widgets that already had an answer
        self.filled: set[Widget] = set()

    @property
    def client(self) -> AsyncDSpaceClient:
        return self.app.client

    def on_mount(self) -> None:
        # What people see depends on who they are
        self.app.session_changed.subscribe(self, self.show_session)

    def show_session(self, session: Session | None) -> None:
        self.query_one(TopBar).show()
        self.action_reload()

    def action_reload(self) -> None:
        """Ask the server again."""

    def bookmark(self) -> Bookmark | None:
        """What leads back to what is on the screen, in the screens where that makes sense."""
        return None

    async def fill(self, widget: Widget, function: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
        """Ask the server for what goes in a widget, which shows that it is loading.

        What it had stays there until the answer comes. A problem is shown in the widget, and the answer is None.
        """
        # A widget that is loading loses the cursor
        had_focus = widget.has_focus or (widget.loading and self.focused is None)
        self.begin(widget)
        answer, problem = None, None
        # If another request took the place of this one, or the screen was closed, nothing below runs
        try:
            answer = await self.app.ask(function, *args, **kwargs)
        except LoginEnded:
            # The app says it once, and then every screen loads again
            pass
        except ServerProblem as raised:
            problem = str(raised)
        self.end(widget, failed=problem is not None)
        if problem and hasattr(widget, "show_problem"):
            widget.show_problem(problem)
        elif problem:
            self.notify(problem, severity="error", markup=False)
        if had_focus and self.focused is None:
            widget.focus()
        # The keys of the widget were off while it was loading
        self.refresh_bindings()
        return answer

    def begin(self, widget: Widget) -> None:
        """Show that a widget is loading."""
        if widget in self.filled:
            refreshing(widget, True)
        else:
            widget.loading = True

    def end(self, widget: Widget, failed: bool = False) -> None:
        """What goes in the widget is here."""
        widget.loading = False
        refreshing(widget, False)
        if failed:
            self.filled.discard(widget)
        else:
            self.filled.add(widget)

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

    TABS = {
        "home": "1 Home",
        "search": "2 Search",
        "communities": "3 Communities",
        "mine": "4 My DSpace",
        "admin": "5 Admin",
    }

    def __init__(self, tab: str):
        super().__init__()
        self.tab = tab

    def compose(self) -> ComposeResult:
        yield Static("dspace-tui", id="name")
        for tab, label in self.TABS.items():
            yield Tab(tab, label, tab == self.tab)
        yield Static(id="activity")
        yield Static(id="server-name")
        yield Static(id="user")

    def on_mount(self) -> None:
        self.show()
        self.timer = self.set_interval(1 / 12, self.turn, pause=True)
        self.watch(self.app, "asking", self.show_activity)
        self.watch(self.app, "renamed", self.show, init=False)

    def show_activity(self, asking: int) -> None:
        """A spinner, while the server has something to answer."""
        if asking and moves(self):
            self.turn()
            self.timer.resume()
        else:
            self.timer.pause()
            self.query_one("#activity", Static).update("")

    def turn(self) -> None:
        self.query_one("#activity", Static).update(spinner())

    def show(self) -> None:
        """Say which server it is and who is logged in."""
        info, session = self.app.client.api_info, self.app.session
        for tab in self.query(Tab):
            shown = {"mine": session is not None, "admin": session is not None and session.is_administrator}
            tab.display = shown.get(tab.tab, True) or tab.tab == self.tab
        self.query_one("#server-name", Static).update(
            Content.assemble(
                (objects.one_line(self.app.settings.names.get(self.app.address) or info.dspaceName), "bold"),
                (f"  {objects.one_line(info.dspaceVersion)}", "$foreground 60%"),
            )
        )
        name = Content.styled(f"● {session.name}", "$text-success") if session else Content("not logged in")
        acting = self.app.myself is not None
        if acting:
            # The footer can have no room for the way back
            name = Content(f"Acting as {session.name} · ^b back")
        self.query_one("#user", Static).update(name)
        self.set_class(acting, "acting")


class ServerList(OptionList):
    """A list of what a server has, or a sentence when there is nothing to list."""

    BINDINGS = [
        Binding("j", "cursor_down", show=False),
        Binding("k", "cursor_up", show=False),
    ]

    def __init__(self, **kwargs: Any):
        super().__init__(markup=False, **kwargs)
        self.sentence: tuple[str, str] | None = None

    def on_mount(self) -> None:
        self.watch(self, "show_vertical_scrollbar", self.make_room, init=False)

    def make_room(self) -> None:
        """The scrollbar takes one column, and comes when the lines are already written."""
        if not self.sentence:
            self.call_after_refresh(self.draw_again)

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
        self.draw_again()

    def draw_again(self) -> None:
        """Write the list again, with the cursor where it is."""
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
        # The cursor stays when they are the same as before
        same = [item.uuid for item in items] == [item.uuid for item in self.items]
        highlighted = self.highlighted if same else 0
        self.items = items
        self.page = page
        self.pages = -(-total // size) if size else 0
        self.border_subtitle = f"{page * size + 1}-{page * size + len(items)} of {total:,}" if items else ""
        if not items:
            self.say(empty)
            return
        self.sentence = None
        self.draw()
        self.highlighted = highlighted

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        self.items = []
        super().say(text, style)
        self.post_message(self.ItemHighlighted(None))

    def draw(self) -> None:
        self.set_options([Option(self.two_lines(item, self.room)) for item in self.items])

    def two_lines(self, item: DSpaceObject, width: int) -> Content:
        date = self.date(item)
        name = Content.styled(objects.title(item), "bold").truncate(width - len(date) - 1, ellipsis=True, pad=True)
        is_item = item.type not in ("community", "collection")
        kind = objects.kind_name(objects.kind(item) if is_item else item.type)
        facts = "; ".join(objects.authors(item)), objects.first(item, "dc.type", "person.jobTitle")
        facts = facts if is_item else (objects.one_line(objects.abstract(item)),)
        about = " · ".join(fact for fact in facts if fact) or ("" if kind else "No author")
        second = Content.assemble((kind, "$text-accent"), "  " if kind and about else "", (about, "$foreground 60%"))
        second = second.truncate(width, ellipsis=True)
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


class MarkList(ResultList):
    """A list where the person marks the ones to do something about. The marks stay in the other pages."""

    BINDINGS = [
        Binding("enter", "select", "Open"),
        Binding("space", "mark", "Mark"),
        Binding("a", "mark_all", "Mark all"),
        Binding("n,right", "turn(1)", "Next", show=False),
        Binding("p,left", "turn(-1)", "Previous", show=False),
    ]

    class MarksChanged(Message):
        """There are more or fewer marks."""

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.marked: dict[str, Any] = {}

    @property
    def current(self) -> Any | None:
        return self.items[self.highlighted] if self.items and self.highlighted is not None else None

    @property
    def chosen(self) -> list[Any]:
        """The ones with a mark, or the one with the cursor when there are none."""
        return list(self.marked.values()) or [one for one in (self.current,) if one is not None]

    def everything(self) -> Sequence[Any]:
        """What ``mark_all`` marks."""
        return self.items

    def mark_of(self, item: Any) -> tuple[str, str] | str:
        return ("✓ ", "bold $text-success") if item.uuid in self.marked else ""

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return bool(self.items) if action in ("mark", "mark_all") else True

    def action_mark(self) -> None:
        item = self.current
        if self.marked.pop(item.uuid, None) is None:
            self.marked[item.uuid] = item
        self.marks_changed()
        self.action_cursor_down()

    def action_mark_all(self) -> None:
        """All of them, or none when all are marked already."""
        these = {item.uuid: item for item in self.everything()}
        if these.keys() <= self.marked.keys():
            self.marked = {uuid: item for uuid, item in self.marked.items() if uuid not in these}
        else:
            self.marked |= these
        self.marks_changed()

    def unmark(self, *items: Any) -> None:
        for item in items:
            self.marked.pop(item.uuid, None)
        self.marks_changed()

    def marks_changed(self) -> None:
        if not self.sentence:
            self.draw_again()
        self.post_message(self.MarksChanged())


class FacetList(ServerList):
    """The values of one or more facets, each with a meter of how many items have it."""

    BINDINGS = [
        Binding("enter", "select", "Filter"),
    ]
    # How far the meters are, from what they had before
    grown: reactive[float] = reactive(1.0, init=False)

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
        # How much of its meter each value has, and had before
        self.parts: dict[tuple[str, str, int], float] = {}
        self.parts_before: dict[tuple[str, str, int], float] = {}
        self.filters: Sequence[str] = []
        self.messages: list[Message | None] = []

    def show(self, facets: Sequence[Facet], filters: Sequence[str] = ()) -> None:
        """Show the facets that have values, after the filters that are already on."""
        self.facets = [facet for facet in facets if facet.values]
        parts = {
            key: value.count / max(other.count for other in facet.values)
            for facet in self.facets
            for key, value in self.keys(facet)
        }
        if parts != self.parts:
            self.parts_before, self.parts = self.parts, parts
            self.set_reactive(FacetList.grown, 0.0)
            self.animate("grown", 1.0, duration=0.5, easing="out_cubic")
        self.filters = filters
        if self.facets or filters:
            self.sentence = None
            self.draw()
        else:
            self.say("Nothing here yet")

    def watch_grown(self, before: float, now: float) -> None:
        # The meters have few squares, so most steps would look the same
        if self.facets and (now == 1 or int(before * 10) != int(now * 10)):
            self.draw_again()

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
            for key, value in self.keys(facet):
                add(self.value_line(key, value, width), self.Chosen(facet.name, value))
            if self.headings and "next" in (facet.links or {}):
                add(Content.styled("more…", "$foreground 60%"), self.MoreWanted(facet.name))
        self.set_options(options)

    @staticmethod
    def keys(facet: Facet) -> Iterator[tuple[tuple[str, str, int], FacetValue]]:
        """What tells each value from the others. Two different ones can have the same label, such as two titles."""
        seen: Counter[str] = Counter()
        for value in facet.values:
            yield (facet.name, value.label, seen[value.label]), value
            seen[value.label] += 1

    def value_line(self, key: tuple[str, str, int], value: FacetValue, width: int) -> Content:
        count = f"{value.count:,}".rjust(6)
        # The name matters more than the meter when there is little room
        squares = 8 if width >= 30 else 3
        label = Content(objects.facet_label(key[0], value.label))
        label = label.truncate(max(width - squares - len(count) - 1, 5), ellipsis=True, pad=True)
        old = self.parts_before.get(key, 0)
        part = old + (self.parts[key] - old) * self.grown
        return Content.assemble(label, " ", meter(self, part, squares), (count, "$foreground 60%"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if chosen := self.messages[event.option_index]:
            self.post_message(chosen)


class Columns(Static):
    """A chart with one column for each value."""

    EIGHTHS = " ▁▂▃▄▅▆▇█"
    # How far the columns are, from what they were before
    grown: reactive[float] = reactive(1.0, init=False)

    def __init__(self, **kwargs: Any):
        super().__init__(markup=False, **kwargs)
        self.values: Sequence[tuple[str, int]] = []
        self.before: dict[str, int] = {}

    def show(self, values: Sequence[tuple[str, int]]) -> None:
        if values != self.values:
            self.before, self.values = dict(self.values), values
            self.set_reactive(Columns.grown, 0.0)
            self.animate("grown", 1.0, duration=0.6, easing="out_cubic")
        self.draw()

    def watch_grown(self) -> None:
        self.draw()

    def show_problem(self, text: str) -> None:
        self.say(text, "$text-error")

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        """A sentence in the place of the columns."""
        self.values = []
        self.update(Content.styled(text, style))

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
        olds = [self.before.get(label, 0) for label, _ in shown]
        most_before = max(olds) or 1
        sizes = [
            old / most_before + (count / most - old / most_before) * self.grown
            for old, (_, count) in zip(olds, shown, strict=True)
        ]
        colors = gradient(self)
        lines = [Content("").join(Content.styled(f"{count:,}".center(room), "$foreground 60%") for _, count in shown)]
        for row in range(tall, 0, -1):
            color = colors.get_color((row - 1) / max(tall - 1, 1)).hex
            cells = (self.EIGHTHS[min(max(round(size * tall * 8) - (row - 1) * 8, 0), 8)] for size in sizes)
            lines.append(Content.styled("".join((cell * (room - 2)).center(room) for cell in cells), color))
        lines.append(Content("".join(label.center(room) for label, _ in shown)))
        self.update(Content("\n").join(lines))
