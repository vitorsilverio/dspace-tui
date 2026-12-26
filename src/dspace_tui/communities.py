"""The communities and collections, as a tree."""

import asyncio

from dspace import DSpaceObject
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.widgets import Footer
from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import ask
from dspace_tui.details import Details
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar


class CommunitiesScreen(ServerScreen):
    """The tree at the left side, and what is in the selected community or collection at the right."""

    AUTO_FOCUS = "#tree"
    BINDINGS = [
        Binding("f", "find_inside", "Search inside"),
        Binding("o", "browser", "Browser"),
    ]
    SIZE = 20
    # Long enough to go through the tree without asking for everything on the way
    PAUSE = 0.25

    def compose(self) -> ComposeResult:
        yield TopBar("communities")
        with Horizontal():
            tree: Tree[DSpaceObject] = Tree("Repository", id="tree", classes="box")
            tree.show_root = False
            tree.guide_depth = 3
            yield tree
            with Vertical(id="selected"):
                yield Details(id="about", classes="box")
                yield ResultList(id="inside", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#tree").border_title = "Communities and collections"
        self.query_one("#about").border_title = "About"
        self.query_one("#inside").border_title = "Recent submissions"
        self.action_reload()

    @property
    def current(self) -> DSpaceObject | None:
        node = self.query_one("#tree", Tree).cursor_node
        return node.data if node else None

    def action_reload(self) -> None:
        self.start(self.load_top(), "tree")

    async def load_top(self) -> None:
        tree = self.query_one("#tree", Tree)
        client = self.client
        found = await self.fill(tree, lambda: list(client.iterate(client.get_top_communities(size=100))))
        if found is None:
            return
        tree.clear()
        for community in found:
            self.add(tree.root, community)
        if not found:
            tree.root.add_leaf("There are no communities yet")
        tree.root.expand()
        tree.move_cursor(tree.root.children[0])

    def add(self, parent: TreeNode, obj: DSpaceObject) -> None:
        collection = obj.type == "collection"
        count = obj.archivedItemsCount
        # A plain string would be read for styles
        label = Text.assemble(
            "▪ " if collection else "",
            objects.title(obj),
            # Servers that don't count say -1
            (f"  {count:,}" if count >= 0 else "", "dim"),
        )
        parent.add(label, data=obj, allow_expand=not collection)

    async def on_tree_node_expanded(self, event: Tree.NodeExpanded) -> None:
        if event.node.data and not event.node.children:
            self.start(self.load_children(event.node), f"node-{event.node.id}")

    async def load_children(self, node: TreeNode) -> None:
        client = self.client

        def children() -> list[DSpaceObject]:
            return [
                *client.iterate(client.get_subcommunities(node.data, size=100)),
                *client.iterate(client.get_community_collections(node.data, size=100)),
            ]

        try:
            found = await ask(children)
        except ServerProblem as problem:
            node.collapse()
            self.notify(str(problem), severity="error", markup=False)
            return
        for child in found:
            self.add(node, child)
        if not found:
            node.allow_expand = False

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        self.query_one("#about", Details).show(event.node.data)
        if event.node.data:
            self.start(self.load_items(event.node.data), "items")

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.node.data and not event.node.allow_expand:
            self.query_one("#inside").focus()

    async def load_items(self, container: DSpaceObject, page: int = 0) -> None:
        await asyncio.sleep(self.PAUSE)
        widget = self.query_one("#inside", ResultList)
        found = await self.fill(
            widget,
            self.client.search,
            dso_type="item",
            scope=container,
            sort="dc.date.accessioned,desc",
            page=page,
            size=self.SIZE,
        )
        if found:
            items = [hit.object for hit in found.hits]
            widget.show(items, page, self.SIZE, found.page.totalElements, "No items here yet.")

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        if self.current:
            self.start(self.load_items(self.current, event.page), "items")

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item)

    def action_find_inside(self) -> None:
        if self.current:
            self.app.find_in(self.current)

    def action_browser(self) -> None:
        if self.current:
            self.open_in_browser(self.current)
