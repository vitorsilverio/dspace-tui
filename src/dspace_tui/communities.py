"""The communities and collections, as a tree."""

import asyncio
from collections.abc import Iterator
from contextlib import suppress
from functools import partial
from typing import Any

from dspace import DSpaceObject
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.widgets import Footer
from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from dspace_tui import batch
from dspace_tui import images
from dspace_tui import objects
from dspace_tui import roles
from dspace_tui.browse import choose_list
from dspace_tui.checkup import CheckupScreen
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.details import Details
from dspace_tui.dialogs import Choice
from dspace_tui.harvest import HarvestScreen
from dspace_tui.images import Picture
from dspace_tui.logo import change_logo
from dspace_tui.logo import find_logo
from dspace_tui.manage import COLLECTION
from dspace_tui.manage import COMMUNITY
from dspace_tui.manage import Confirmation
from dspace_tui.manage import ObjectEditor
from dspace_tui.manage import allowed
from dspace_tui.mapping import MappedItemsScreen
from dspace_tui.me import subscription_form
from dspace_tui.me import subscription_to
from dspace_tui.metadata import MetadataScreen
from dspace_tui.motion import moves
from dspace_tui.motion import spinner
from dspace_tui.policies import PermissionsScreen
from dspace_tui.settings import Bookmark
from dspace_tui.statistics import StatisticsScreen
from dspace_tui.template import TemplateScreen
from dspace_tui.waiting import WaitingScreen
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# What someone may do with a community or a collection, by the feature of the server that allows it. The other
# two follow from being an administrator and from canEditMetadata
MANAGE = {
    "canCreateCommunities": "New community in it…",
    "canCreateCollections": "New collection in it…",
    "top": "New community at the top…",
    "canEditMetadata": "Edit it…",
    "metadata": "All its metadata…",
    "logo": "Logo…",
    "template": "What new items start with…",
    "canManageMappings": "Items of other collections in it…",
    "canManagePolicies": "Permissions…",
    "roles": "Roles: administrators, reviewers…",
    "waiting": "What waits to enter it…",
    "check": "Check its metadata…",
    "harvest": "Copy items from another repository…",
    "canDelete": "Delete it…",
}


# Whether the person can get emails about it
WATCH = "canSubscribeDso"


class CommunitiesScreen(ServerScreen):
    """The tree at the left side, and what is in the selected community or collection at the right."""

    AUTO_FOCUS = "#tree"
    BINDINGS = [
        Binding("f", "find_inside", "Search inside"),
        Binding("b", "browse", "Browse"),
        Binding("w", "watch", "Watch"),
        Binding("e", "manage", "Manage"),
        Binding("t", "statistics", "Statistics"),
        Binding("o", "browser", "Browser"),
        Binding("asterisk", "app.bookmark", "Bookmark", key_display="*"),
        # They work here too, but the footer has no room for them
        Binding("r", "reload", "Reload", show=False),
        Binding("l", "app.account", "Account", show=False),
        Binding("c", "app.servers", "Servers", show=False),
    ]
    SIZE = 20
    # Long enough to go through the tree without asking for everything on the way
    PAUSE = 0.25

    def __init__(self):
        super().__init__()
        # What the person may do with the selected one
        self.may: frozenset[str] = frozenset()
        # What was open in the tree, and where the cursor was, while it loads again
        self.opened: set[str] = set()
        self.selected: str | None = None
        # Which one has the items that are on the screen
        self.shown_in: str | None = None

    def compose(self) -> ComposeResult:
        yield TopBar("communities")
        with Horizontal():
            tree: Tree[DSpaceObject] = Tree("Repository", id="tree", classes="box")
            tree.show_root = False
            tree.guide_depth = 3
            yield tree
            with Vertical(id="selected"):
                with Horizontal(id="who"):
                    yield Details(id="about", classes="box")
                    yield Picture(id="logo")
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

    def bookmark(self) -> Bookmark | None:
        return Bookmark(objects.title(one), one.type, {"id": one.uuid}) if (one := self.current) else None

    def action_reload(self) -> None:
        self.remember()
        self.start(self.load_top(), "tree")

    async def go_to(self, obj: DSpaceObject) -> None:
        """Open what it is in, and put the cursor on it."""
        client = self.client

        async def above() -> list[str]:
            found = []
            parent = await (client.get_collection_parent if obj.type == "collection" else client.get_community_parent)(
                obj
            )
            while parent:
                found.append(parent.uuid)
                parent = await client.get_community_parent(parent)
            return found

        try:
            places = await self.app.ask(above)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        self.remember()
        self.opened |= set(places)
        self.selected = obj.uuid
        self.start(self.load_top(), "tree")

    def remember(self) -> None:
        """Keep how the tree is, for when it has other nodes."""

        def inside(node: TreeNode) -> Iterator[TreeNode]:
            for child in node.children:
                yield child
                yield from inside(child)

        nodes = [node for node in inside(self.query_one("#tree", Tree).root) if node.data]
        # Another reload may still be putting back what was open
        self.opened |= {node.data.uuid for node in nodes if node.is_expanded}
        self.opened -= {node.data.uuid for node in nodes if node.is_collapsed and node.children}
        if self.current:
            self.selected = self.current.uuid

    async def load_top(self) -> None:
        tree = self.query_one("#tree", Tree)
        client = self.client
        found = await self.fill(tree, every, client, client.get_top_communities(size=100))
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
        node = parent.add(self.label(obj), data=obj, allow_expand=obj.type != "collection")
        if obj.uuid in self.opened:
            self.opened.discard(obj.uuid)
            node.expand()
        if obj.uuid == self.selected:
            self.selected = None
            # A node only has a line after the tree is drawn
            self.call_after_refresh(self.query_one("#tree", Tree).move_cursor, node)

    @staticmethod
    def label(obj: DSpaceObject) -> Text:
        count = obj.archivedItemsCount
        # A plain string would be read for styles
        return Text.assemble(
            "▪ " if obj.type == "collection" else "",
            objects.title(obj),
            # Servers that don't count say -1
            (f"  {count:,}" if count >= 0 else "", "dim"),
        )

    async def on_tree_node_expanded(self, event: Tree.NodeExpanded) -> None:
        if event.node.data and not event.node.children:
            self.start(self.load_children(event.node), f"node-{event.node.id}")

    async def load_children(self, node: TreeNode) -> None:
        client = self.client

        async def children() -> list[DSpaceObject]:
            communities, collections = await asyncio.gather(
                every(client, client.get_subcommunities(node.data, size=100)),
                every(client, client.get_community_collections(node.data, size=100)),
            )
            return [*communities, *collections]

        turning = self.set_interval(1 / 12, partial(self.turn, node), pause=not moves(self))
        try:
            found = await self.app.ask(children)
        except ServerProblem as problem:
            node.collapse()
            self.notify(str(problem), severity="error", markup=False)
            return
        finally:
            turning.stop()
            node.set_label(self.label(node.data))
        for child in found:
            self.add(node, child)
        if not found:
            node.allow_expand = False

    def turn(self, node: TreeNode) -> None:
        """The spinner of a community that is opening."""
        node.set_label(Text.assemble(self.label(node.data), (f"  {spinner()}", self.app.theme_variables["primary"])))

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        self.query_one("#about", Details).show(event.node.data)
        self.start(self.load_permissions(event.node.data), "permissions")
        self.start(self.load_logo(event.node.data), "logo")
        if event.node.data:
            self.start(self.load_items(event.node.data), "items")

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.node.data and not event.node.allow_expand:
            self.query_one("#inside").focus()

    async def load_items(self, container: DSpaceObject, page: int = 0) -> None:
        await asyncio.sleep(self.PAUSE)
        widget = self.query_one("#inside", ResultList)
        if container.uuid != self.shown_in:
            # What is there is in another one, so it doesn't stay while this loads
            self.filled.discard(widget)
            self.shown_in = container.uuid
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

    async def load_logo(self, obj: DSpaceObject | None) -> None:
        widget = self.query_one("#logo", Picture)
        widget.show(None)
        if obj is None or not images.available():
            return
        await asyncio.sleep(self.PAUSE)

        async def find() -> Any:
            logo = await find_logo(self.client, obj)
            return await images.fetch(self.client, logo)

        # Most have none, so nothing says that it is loading or that it failed
        with suppress(ServerProblem):
            widget.show(await self.app.ask(find))

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        if self.current:
            self.start(self.load_items(self.current, event.page), "items")

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item)

    def action_find_inside(self) -> None:
        if self.current:
            self.app.find_in(self.current)

    def action_browse(self) -> None:
        self.start(choose_list(self, self.current), "lists")

    def action_statistics(self) -> None:
        if self.current:
            self.app.push_screen(StatisticsScreen(self.current, "communities"))

    def action_browser(self) -> None:
        if self.current:
            self.open_in_browser(self.current)

    # Changing them

    async def load_permissions(self, obj: DSpaceObject | None) -> None:
        self.may = frozenset()
        self.refresh_bindings()
        session = self.app.session
        if session and obj:
            await asyncio.sleep(self.PAUSE)
            # Without the answer there is nothing to manage, and the rest of the screen says what is wrong
            with suppress(ServerProblem):
                features = {
                    WATCH,
                    *(name for name in MANAGE if name.startswith("can")),
                    *roles.FEATURES,
                    "administratorOf",
                }
                self.may = await self.app.ask(allowed, self.client, session.user, obj, *features, "administratorOf")
            self.refresh_bindings()

    @property
    def is_administrator(self) -> bool:
        session = self.app.session
        return session is not None and "administratorOf" in session.may

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "watch":
            return WATCH in self.may
        return bool(self.may - {WATCH}) or self.is_administrator if action == "manage" else True

    def action_watch(self) -> None:
        self.start(self.watch_it(self.current), "watch")

    async def watch_it(self, obj: DSpaceObject) -> None:
        """Ask how often to get emails about what is new in it."""
        user = self.app.session.user
        try:
            old = await self.app.ask(subscription_to, self.client, user, obj)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return

        def saved(done: bool | None) -> None:
            if done:
                self.notify("Saved. Your account has the list of what you watch.")

        self.app.push_screen(subscription_form(self.client, user, obj, old), saved)

    def action_manage(self) -> None:
        obj = self.current
        may = self.may | ({"metadata", "logo"} if "canEditMetadata" in self.may else set())
        may |= {"template"} if obj and obj.type == "collection" and "canEditMetadata" in self.may else set()
        may |= {"roles"} if obj and roles.roles_of(obj, self.may) else set()
        may |= {"harvest"} if obj and obj.type == "collection" and "administratorOf" in self.may else set()
        may |= {"top"} if self.is_administrator else set()
        # The server only shows the submissions of the others to who administers all of it
        may |= {"waiting", "check"} if obj and self.is_administrator else set()
        choices = {name: label for name, label in MANAGE.items() if name in may}
        if obj and "administratorOf" in self.may:
            # Before the last one, which is to delete it
            last = {name: choices.pop(name) for name in ("canDelete",) if name in choices}
            choices |= batch.actions_for(obj, self.app.session) | last
        self.app.push_screen(Choice(objects.title(obj) if obj else "Repository", choices), self.manage)

    def manage(self, chosen: str | None) -> None:
        node = self.query_one("#tree", Tree).cursor_node
        obj = self.current
        match chosen:
            case "top":
                self.create(None, "community")
            case "canCreateCommunities":
                self.create(node, "community")
            case "canCreateCollections":
                self.start(self.create_collection(node), "create")
            case "canEditMetadata":
                fields = COLLECTION if obj.type == "collection" else COMMUNITY
                editor = ObjectEditor(f"Edit this {obj.type}", fields, obj)
                self.app.push_screen(editor, lambda done: self.renew(node, editor.saved) if done else None)
            case "metadata":
                screen = MetadataScreen(obj, "communities")
                self.app.push_screen(screen, lambda _: self.renew(node, screen.obj))
            case "logo":
                self.start(change_logo(self, obj, lambda: self.start(self.load_logo(self.current), "logo")), "choose")
            case "template":
                self.app.push_screen(TemplateScreen(obj, "communities"))
            case "canManageMappings":
                self.app.push_screen(MappedItemsScreen(obj, "communities"), lambda _: self.action_reload())
            case "canManagePolicies":
                self.app.push_screen(PermissionsScreen(obj, "communities"))
            case "roles":
                self.app.push_screen(roles.RolesScreen(obj, "communities", self.may))
            case "waiting":
                self.app.push_screen(WaitingScreen("communities", scope=obj))
            case "check":
                self.app.push_screen(CheckupScreen(obj, "communities"))
            case "harvest":
                self.app.push_screen(HarvestScreen(obj, "communities"), lambda _: self.action_reload())
            case "canDelete":
                self.delete(node)
            case action if action in batch.ACTIONS:
                batch.start(self, action, obj)

    async def create_collection(self, node: TreeNode) -> None:
        client = self.client
        kinds: list[str] = []
        # Only some repositories have different kinds of item
        with suppress(ServerProblem):
            found = await self.app.ask(every, client, client.get_entity_types(size=100))
            kinds = [kind.label for kind in found if kind.label != "none"]
        self.create(node, "collection", kinds)

    def create(self, node: TreeNode | None, kind: str, kinds: list[str] | tuple[()] = ()) -> None:
        """Ask for the metadata of a new one. Without a node, it goes to the top."""
        client = self.client

        async def send(metadata: dict[str, str]) -> DSpaceObject:
            if kind == "collection":
                return await client.create_collection(metadata, node.data)
            return await client.create_community(metadata, node.data if node else None)

        def created(done: bool | None) -> None:
            if done:
                self.start(self.load_again(node, editor.saved), "tree")

        title = f"New {kind} in {objects.title(node.data)}" if node else "New community"
        editor = ObjectEditor(title, COLLECTION if kind == "collection" else COMMUNITY, create=send, kinds=kinds)
        self.app.push_screen(editor, created)

    async def load_again(self, node: TreeNode | None, obj: DSpaceObject | None = None) -> None:
        """Load what is in a community, or at the top, and put the cursor on one of them or on the community."""
        self.remember()
        if obj:
            self.selected = obj.uuid
        if node is None:
            await self.load_top()
            return
        if obj is None:
            self.query_one("#tree", Tree).move_cursor(node)
        node.remove_children()
        node.allow_expand = True
        await self.load_children(node)
        node.expand()

    def renew(self, node: TreeNode, obj: DSpaceObject) -> None:
        node.data = obj
        node.set_label(self.label(obj))
        if self.current is obj:
            self.query_one("#about", Details).show(obj)

    def delete(self, node: TreeNode) -> None:
        obj = node.data
        inside = "all the communities, collections and items in it" if obj.type == "community" else "all its items"
        count = f" It has {obj.archivedItemsCount:,} items." if obj.archivedItemsCount > 0 else ""
        text = f"{objects.title(obj)}\n\nIt is deleted with {inside}, and nobody can bring them back.{count}"
        remove = self.client.delete_community if obj.type == "community" else self.client.delete_collection

        def deleted(done: bool | None) -> None:
            if done:
                self.notify("It was deleted.")
                self.start(self.load_again(None if node.parent.is_root else node.parent), "tree")

        self.app.push_screen(Confirmation(f"Delete this {obj.type}", text, lambda: remove(obj)), deleted)
