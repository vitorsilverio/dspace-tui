"""Going through everything in order: the authors, the subjects, the titles and the other lists of the repository."""

import asyncio
from dataclasses import dataclass
from typing import Any

from dspace import DSpaceObject
from dspace import SearchFilter
from dspace import VocabularyEntry
from dspace.dspace_objects import BrowseEntry
from dspace.dspace_objects import BrowseIndex
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import Tree
from textual.widgets.option_list import Option
from textual.widgets.tree import TreeNode

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.details import Details
from dspace_tui.dialogs import Choice
from dspace_tui.settings import Bookmark
from dspace_tui.settings import place_of
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# The lists that every DSpace starts with. Repositories can have others
NAMES = {
    "title": "Titles",
    "author": "Authors",
    "subject": "Subjects",
    "dateissued": "Dates issued",
    "dateaccessioned": "Dates added",
    "type": "Types",
    "srsc": "Subject categories",
    "nsi": "Norwegian science index",
}


def name_of(index: BrowseIndex) -> str:
    return NAMES.get(index.id) or objects.readable(index.id)


@dataclass(frozen=True)
class Value:
    """An author, a subject or something else that items have, for a list."""

    entry: BrowseEntry

    @property
    def uuid(self) -> str:
        # What tells one from the others, as the uuid does with items
        return f"{self.entry.value} {self.entry.authority}"


class ValueList(ResultList):
    """The values, one line each, with how many items have each one."""

    def draw(self) -> None:
        self.set_options(Option(self.line(one.entry, self.room)) for one in self.items)

    @staticmethod
    def line(entry: BrowseEntry, width: int) -> Content:
        count = f"{entry.count:,}"
        name = Content(objects.one_line(entry.value) or "–")
        name = name.truncate(max(width - len(count) - 1, 5), ellipsis=True, pad=True)
        return Content.assemble(name, " ", (count, "$foreground 60%"))


class BrowseScreen(ServerScreen):
    """One of the lists. The ones with values, such as the authors, have the items of each at the right side."""

    BINDINGS = [
        Binding("b", "other", "Another list"),
        Binding("s", "turn_around", "Reverse"),
        Binding("f", "find", "Starts with"),
        Binding("asterisk", "app.bookmark", "Bookmark", key_display="*"),
        *QUIET,
        Binding("escape", "back", "Back"),
    ]
    SIZE = 50
    PAUSE = 0.25

    def __init__(self, index: BrowseIndex, scope: DSpaceObject | None, tab: str):
        super().__init__()
        self.index = index
        self.scope = scope
        self.tab = tab
        # The newest dates first, and the rest from A to Z
        self.backwards = index.dataType == "date"
        # What to start with
        self.starts = ""
        # Whose items are at the right side
        self.current: BrowseEntry | VocabularyEntry | None = None
        self.AUTO_FOCUS = "#terms" if self.is_tree else "#values" if self.has_values else "#found"

    @property
    def has_values(self) -> bool:
        return self.index.browseType == "valueList"

    @property
    def is_tree(self) -> bool:
        return self.index.browseType == "hierarchicalBrowse"

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        if not self.is_tree:
            hint = "A year, to start there" if self.index.dataType == "date" else "The first letters"
            yield Input(self.starts, placeholder=hint, id="starts", classes="box")
        with Horizontal():
            if self.is_tree:
                tree: Tree[VocabularyEntry] = Tree("", id="terms", classes="box")
                tree.show_root = False
                tree.guide_depth = 3
                yield tree
            elif self.has_values:
                yield ValueList(id="values", classes="box")
            yield ResultList(date=lambda item: objects.first(item, "dc.date.issued")[:10], id="found", classes="box")
            if not self.is_tree and not self.has_values:
                yield Details(id="preview", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        place = f" · {objects.title(self.scope)}" if self.scope else ""
        self.main.border_title = Content(f"{name_of(self.index)}{place}")
        if self.main.id != "found":
            self.query_one("#found").border_title = "Items"
        else:
            self.query_one("#preview").border_title = "Item"
        if not self.is_tree:
            self.query_one("#starts").border_title = "Starts with"
        self.action_reload()

    def bookmark(self) -> Bookmark:
        name, one = name_of(self.index), self.current
        place = {"in": place_of(self.scope)} if self.scope else {}
        inside = [objects.title(self.scope)] if self.scope else []
        value = objects.one_line(one.value) if one and self.focused is self.query_one("#found") else ""
        if self.is_tree and value:
            # A tree has no place to start from, but a search has the same items
            has_it = {"field": self.index.facetType or "subject", "how": "equals", "value": one.value, "label": value}
            return Bookmark(" · ".join([value, *inside]), "search", {"filters": [has_it], **place})
        starts = "" if self.is_tree else value or self.query_one("#starts", Input).value.strip()
        where = {"list": self.index.id, "starts": starts, "backwards": self.backwards}
        where = {key: value for key, value in where.items() if value}
        return Bookmark(" · ".join([name, *([starts] if starts else []), *inside]), "list", {**where, **place})

    @property
    def main(self) -> ResultList | Tree:
        """The list itself."""
        return self.query_one(self.AUTO_FOCUS)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return not self.is_tree if action in ("turn_around", "find") else True

    def action_reload(self) -> None:
        self.start(self.load_tree() if self.is_tree else self.load(self.main.page))

    async def load(self, page: int = 0) -> None:
        """A page of the list."""
        ask = self.client.get_browse_entries if self.has_values else self.client.get_browse_items
        starts = self.query_one("#starts", Input).value.strip()
        order = "default,DESC" if self.backwards else "default,ASC"
        found = await self.fill(
            self.main,
            ask,
            self.index,
            page=page,
            size=self.SIZE,
            sort=order,
            scope=self.scope,
            starts_with=starts or None,
        )
        if found:
            items = [Value(one) for one in found.objects] if self.has_values else found.objects
            empty = "Nothing starts with this." if starts else "Nothing here yet."
            self.main.show(items, page, self.SIZE, found.page.totalElements, empty)

    async def load_items(self, page: int = 0) -> None:
        """The items of the value with the cursor."""
        await asyncio.sleep(self.PAUSE)
        client, one, widget = self.client, self.current, self.query_one("#found", ResultList)
        if isinstance(one, VocabularyEntry):
            has_it = SearchFilter(name=self.index.facetType or "subject", value=one.value, operator="equals")
            found = await self.fill(
                widget, client.search, dso_type="item", filters=[has_it], scope=self.scope, page=page, size=self.SIZE
            )
            items = [hit.object for hit in found.hits] if found else []
        else:
            found = await self.fill(
                widget,
                client.get_browse_items,
                self.index,
                value=one.value,
                authority=one.authority,
                scope=self.scope,
                page=page,
                size=self.SIZE,
            )
            items = found.objects if found else []
        if found:
            widget.show(items, page, self.SIZE, found.page.totalElements, "No items have it.")

    def show_items(self, one: BrowseEntry | VocabularyEntry | None) -> None:
        widget = self.query_one("#found", ResultList)
        # What is there is of another one, so it doesn't stay while this loads
        self.filled.discard(widget)
        self.current = one
        if one is None:
            widget.say("")
            return
        self.start(self.load_items(), "items")

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        if self.focused is self.main:
            self.start(self.load(event.page))
        else:
            self.start(self.load_items(event.page), "items")

    def on_result_list_item_highlighted(self, event: ResultList.ItemHighlighted) -> None:
        if isinstance(event.item, Value):
            self.show_items(event.item.entry)
        elif not self.is_tree and not self.has_values:
            self.query_one("#preview", Details).show(event.item)

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        if isinstance(event.item, Value):
            self.query_one("#found").focus()
        else:
            self.app.open_item(event.item)

    def on_input_submitted(self) -> None:
        self.start(self.load())
        self.main.focus()

    # The ones that are a tree, such as the categories of subjects

    async def load_tree(self) -> None:
        tree, client = self.query_one("#terms", Tree), self.client
        found = await self.fill(
            tree, lambda: every(client, client.get_top_vocabulary_entries(self.index.vocabulary, size=100))
        )
        if found is not None:
            tree.clear()
            self.add(tree.root, found)
            tree.root.expand()
            tree.move_cursor(tree.root.children[0] if found else None)

    @staticmethod
    def add(parent: TreeNode, entries: list[VocabularyEntry]) -> None:
        for one in entries:
            name = Text(objects.one_line(one.display or one.value))
            parent.add(name, data=one, allow_expand=(one.otherInformation or {}).get("hasChildren") == "true")

    async def on_tree_node_expanded(self, event: Tree.NodeExpanded) -> None:
        if event.node.data and not event.node.children:
            self.start(self.load_children(event.node), f"node-{event.node.id}")

    async def load_children(self, node: TreeNode) -> None:
        client = self.client
        try:
            found = await self.app.ask(
                lambda: every(client, client.get_vocabulary_entry_children(node.data.id, size=100))
            )
        except ServerProblem as problem:
            node.collapse()
            self.notify(str(problem), severity="error", markup=False)
        else:
            self.add(node, found)

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        self.show_items(event.node.data)

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if not event.node.allow_expand:
            self.query_one("#found").focus()

    # The keys

    def action_find(self) -> None:
        self.query_one("#starts").focus()

    def action_turn_around(self) -> None:
        self.backwards = not self.backwards
        self.start(self.load())

    def action_other(self) -> None:
        self.start(choose_list(self, self.scope, instead=True), "lists")

    def action_back(self) -> None:
        """From the items to the values, and from there to where the person was."""
        if self.focused in (self.main, None):
            self.dismiss()
        else:
            self.main.focus()


async def choose_list(screen: ServerScreen, scope: DSpaceObject | None = None, instead: bool = False) -> None:
    """Ask which list, and open it."""
    app, client = screen.app, screen.client
    try:
        found = await app.ask(lambda: every(client, client.get_browse_indexes(size=100)))
    except ServerProblem as problem:
        screen.notify(str(problem), severity="error", markup=False)
        return
    # The order of the web interface is the one of the server. A list on a map has no place here
    indexes: dict[str, Any] = {
        one.id: one for one in found if one.browseType in ("flatBrowse", "valueList", "hierarchicalBrowse")
    }
    current = screen.index.id if isinstance(screen, BrowseScreen) else None

    def chosen(name: str | None) -> None:
        if name:
            new = BrowseScreen(indexes[name], scope, app.tab)
            if instead:
                app.switch_screen(new)
            else:
                app.push_screen(new)

    title = f"Browse {objects.title(scope)} by" if scope else "Browse by"
    app.push_screen(Choice(title, {name: name_of(one) for name, one in indexes.items()}, current), chosen)
